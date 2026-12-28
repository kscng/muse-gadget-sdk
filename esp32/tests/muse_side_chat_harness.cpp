/*
 * Copyright (c) Meta Platforms, Inc. and affiliates.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/* Settings > Chat's side chats in the voice session (muse_chat_session.cpp, sliced into side_chat.inc by
 * test_muse_side_chat.py): the stream table, open_stream(), disconnect(), the side-chat subscription, turn_start(),
 * turn_begin(), open_note(), send_chat(), text_begin(), the ack, the inbound dispatch with on_http_error() and emit(),
 * and a live call's thread (muse_session_call_thread_live()), against a fake Noise session, a fake Muse and a fake
 * settings store that tells a store made on the session's own task (its stack is in PSRAM) from one handed off. One
 * mode per argument. */

#include <cassert>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <new>
#include <string>
#include <vector>

#include "host_compat.h"
#include "cJSON.h"
#include "muse_chat.h"
#include "muse_chat_priv.h"
#include "muse_options.h"
#include "muse_resend.h"

#define CONFIG_MUSE_RESEND_NOTES 1   /* a refused note is dropped, one worth another try is kept: say which */
#define MALLOC_CAP_SPIRAM 0
#define MALLOC_CAP_8BIT 0
#define MUSE_CHAT_SESSION_MAX 36   /* muse_settings.h */

/* every check holds in every build of this harness */
#define CHECK(c) ((c) ? (void)0 : (fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #c), abort()))

static bool s_verbose = getenv("MUSE_SIDE_VERBOSE") != nullptr;
static int64_t s_now = 1000000;
static int64_t now_us() { return s_now; }
[[maybe_unused]] static const char *TAG = "test";
static void log_line(const char *fmt, ...)
{
    if (!s_verbose) return;
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
}
#define ESP_LOGI(tag, ...) log_line(__VA_ARGS__)
#define ESP_LOGW(tag, ...) log_line(__VA_ARGS__)
#define ESP_LOGE(tag, ...) log_line(__VA_ARGS__)

static void *heap_caps_realloc(void *p, size_t n, int) { return realloc(p, n); }
static void heap_caps_free(void *p) { free(p); }
static uint32_t esp_random() { return 0x1234abcd; }
static uint8_t s_random_seed;
static void esp_fill_random(void *buf, size_t n)
{
    s_random_seed++;
    for (size_t i = 0; i < n; i++) static_cast<uint8_t *>(buf)[i] = (uint8_t)(s_random_seed * 16 + i);
}
typedef struct esp_tls { int unused; } esp_tls_t;
static void esp_tls_conn_destroy(esp_tls_t *) {}
static constexpr bool kNoNet = true;
typedef int TickType_t;
#define pdMS_TO_TICKS(ms) (ms)
typedef void *QueueHandle_t;

/* ---- The Noise session's surface, recorded ---- */

enum class ServiceType { Daemon, Gadget };
struct StringView {
    const char *s = "";
    size_t n = 0;
    StringView() = default;
    explicit StringView(const char *v) : s(v), n(strlen(v)) {}
    const char *data() const { return s; }
    size_t size() const { return n; }
};
struct HeaderView { StringView key, value; };
template <typename T> struct Span {
    T *p = nullptr;
    size_t n = 0;
    Span() = default;
    Span(T *ptr, size_t len) : p(ptr), n(len) {}
    size_t size() const { return n; }
    T &operator[](size_t i) const { return p[i]; }
};
struct ConstByteSpan {
    const uint8_t *p = nullptr;
    size_t n = 0;
    ConstByteSpan() = default;
    ConstByteSpan(const uint8_t *ptr, size_t len) : p(ptr), n(len) {}
    const uint8_t *data() const { return p; }
    size_t size() const { return n; }
    bool empty() const { return !n; }
};
struct ByteSpan { ByteSpan(uint8_t *, size_t) {} };
struct ApplicationRequestView {
    StringView verb, path;
    Span<const HeaderView> headers;
    ConstByteSpan body;
    bool end_body = false;
};
struct ApplicationResponseView {
    int status = 0;
    Span<const HeaderView> headers;
    ConstByteSpan body;
    bool end_body = false;
};
struct BodyChunkView { ConstByteSpan data; bool end_body; };
enum class ResetCode { Cancelled };
struct ResetView { ResetCode code; StringView reason; };
enum class ServiceFrameKind { Response, BodyChunk, Reset };
struct DecodedServiceFrame {
    int64_t stream_id;
    ServiceFrameKind kind;
    ApplicationResponseView response;
    BodyChunkView body_chunk;
    ResetView reset;
};
struct Result {
    bool good;
    bool ok() const { return good; }
    struct { const char *str() const { return "refused"; } } s;
    decltype(s) status() const { return s; }
};

/* Every request any connection sent, in order. */
struct Request { int conn; int64_t id; std::string path, body; bool reset; };
static std::vector<Request> s_requests;
static int s_conn_serial;
static std::string s_refuse_path;   /* the next request for this path is refused (the connection broke) */

class ClientSession {
public:
    int serial;
    explicit ClientSession(int n) : serial(n) {}
    ~ClientSession() {}
    Request *find(int64_t id)
    {
        for (auto &r : s_requests) if (r.conn == serial && r.id == id) return &r;
        return nullptr;
    }
    Result StartOutboundApplicationRequest(ServiceType, int64_t id, const ApplicationRequestView &req, ByteSpan,
                                           ByteSpan)
    {
        if (!s_refuse_path.empty() && s_refuse_path == req.path.s) {
            s_refuse_path.clear();
            return { false, {} };
        }
        s_requests.push_back({ serial, id, req.path.s,
                               std::string(reinterpret_cast<const char *>(req.body.data()), req.body.size()), false });
        return { true, {} };
    }
    Result StartOutboundBodyChunk(ServiceType, int64_t id, const BodyChunkView &chunk, ByteSpan, ByteSpan)
    {
        Request *r = find(id);
        CHECK(r && !r->reset);
        r->body.append(reinterpret_cast<const char *>(chunk.data.data()), chunk.data.size());
        return { true, {} };
    }
    Result StartOutboundReset(ServiceType, int64_t id, const ResetView &, ByteSpan, ByteSpan)
    {
        Request *r = find(id);
        CHECK(r);
        r->reset = true;
        return { true, {} };
    }
};
class PsaCryptoBackend { public: ~PsaCryptoBackend() {} };

struct conn_t {
    esp_tls_t *tls;
    PsaCryptoBackend *crypto;
    ClientSession *session;
    uint8_t *ws, *rx, *tf, *sr, *svc, *env;
    int64_t next_id;
    int64_t sub_id;
    int64_t last_rx_us, last_ping_us, last_use_us;
};
static conn_t s_conn;
static bool s_connected;
static bool flush_outbound(conn_t *, bool * = nullptr) { return true; }

/* ---- Settings > Chat's store (muse_settings.c's contract) ---- */

/* The session's task has its stack in PSRAM: a store made there before the call returns (a flash write) asserts on
 * boards that turn the cache off for one. muse_settings_set_chat_session() is such a store (the UI's);
 * muse_settings_replace_chat_session() hands it to a task of its own. */
static char s_chosen[MUSE_CHAT_SESSION_MAX + 1], s_side[MUSE_CHAT_SESSION_MAX + 1];
static int s_session_stores, s_replaces;
void muse_settings_chat_session(char *out, size_t n) { strlcpy(out, s_chosen, n); }
bool muse_settings_set_chat_session(const char *id)
{
    s_session_stores++;
    strlcpy(s_chosen, id, sizeof(s_chosen));
    if (id[0]) strlcpy(s_side, id, sizeof(s_side));
    return true;
}
[[maybe_unused]] bool muse_settings_replace_chat_session(const char *was, const char *id)
{
    s_replaces++;
    if (strcmp(s_chosen, was)) return false;
    strlcpy(s_chosen, id, sizeof(s_chosen));
    strlcpy(s_side, id, sizeof(s_side));
    return true;
}
/* The UI's choice (Settings > Chat), on its own task. */
static void choose(const char *id)
{
    strlcpy(s_chosen, id, sizeof(s_chosen));
    if (id[0]) strlcpy(s_side, id, sizeof(s_side));
}

/* ---- What the sliced code calls besides ---- */

struct resampler_t { uint32_t step, pos; int16_t prev; };
static void resampler_init(resampler_t *, int, int) {}

#include "side_chat_head.inc"   /* constants, kind_t, stream_t */

enum phase_t : uint8_t { P_IDLE, P_LISTEN, P_WAIT_FINAL, P_WAIT_REPLY };
struct turn_t {
    phase_t phase;
    uint32_t gen;
    bool text;
    bool end_requested, end_sent, chat_posted, acked;
    int64_t dict_id, chat_id;
    int64_t start_us, chat_us, last_event_us;
    resampler_t up;
    uint8_t *chunk;
    uint8_t *note;
    size_t note_len;
    size_t body_sent;
    char sid[MUSE_CHAT_SESSION_MAX + 1];
    bool note_up;
    int note_status;
    bool note_moved;
    char *texts;
    char user_ids[2][80];
    struct cJSON *held[16];
    int nheld;
    int tts_msg;
    bool silent;
    uint8_t *mp3;
    size_t mp3_len;
};
static turn_t s_turn;
[[maybe_unused]] static struct { bool active; } s_pending;   /* a reply that outlived its turn, on its way */
static int64_t s_marks[4];
static char s_reply_shown[EV_TEXT];
static int64_t s_last_seq, s_last_row_seq, s_last_user_seq;
enum mark_t { M_ACK, M_SENT };
static void mark(mark_t) {}
static void tts_cancel(void) {}
static void tts_end(stream_t *, bool) {}
static void tts_data(const uint8_t *, size_t) {}
static void on_event(cJSON *) {}
static void on_dictation_line(cJSON *) {}
static void on_dictation_end(bool) {}
void muse_chat_console(const char *, const char *, const char *, ...) {}
extern "C" void muse_chat_tail_words(const char *text, char *out, size_t cap) { strlcpy(out, text, cap); }
extern "C" void muse_chat_wav_header(uint8_t h[MUSE_CHAT_WAV_HEADER], uint32_t) { memset(h, 0, MUSE_CHAT_WAV_HEADER); }
static const char *s_node = "gadget-0a1b2c";
extern "C" const char *muse_chat_node_id(void) { return s_node; }
bool muse_chat_configured() { return true; }

/* The voice task's events, as emit() queues them. */
struct ev_t {
    muse_chat_ev_t type;
    uint32_t gen;
    char text[EV_TEXT];
    muse_chat_fail_t fail;
};
static std::vector<ev_t> s_events_seen;
static QueueHandle_t s_events = &s_events_seen;
static int xQueueSend(QueueHandle_t, const void *ev, TickType_t)
{
    s_events_seen.push_back(*static_cast<const ev_t *>(ev));
    return 1;
}

/* Muse's options question (muse_options.c): only whether it was let go. */
static bool s_option_sending;
static muse_options_t s_option_a, s_option_b;
static muse_options_t *s_option_send = &s_option_a, *s_option_save = &s_option_b;
static int64_t s_option_state_us;
static int s_options_cleared;
void muse_options_clear(void) { s_options_cleared++; }
void muse_options_disconnected(void) {}
void muse_options_result(uint32_t, muse_options_status_t, bool, const char *) {}
cJSON *muse_options_state_body(const muse_options_t *, const char *) { return nullptr; }
bool muse_options_state_response(const muse_options_t *, const cJSON *) { return false; }
enum muse_presence_t { MUSE_PRESENCE_UNKNOWN };
static void muse_state_set_presence(muse_presence_t, const char *) {}

static bool s_call;   /* a realtime call is starting, running or ending */
static bool call_busy(void);

/* The ack's ids (the session's take_ack also judges the replies held before it, which this harness has none of). */
static void take_ack(cJSON *obj)
{
    const char *keys[] = { "message_id", "reply_to_message_id" };
    for (int k = 0; k < 2; k++) {
        const char *id = cJSON_GetStringValue(cJSON_GetObjectItem(obj, keys[k]));
        if (id) strlcpy(s_turn.user_ids[k], id, sizeof(s_turn.user_ids[k]));
    }
    s_turn.acked = true;
}

static void disconnect(const char *why);
static bool open_subscription(void);
static bool open_note(void);
static int s_connects;
/* What ensure_connected() does here: a new fake session and its buffers, then connect_once()'s subscription. */
static bool ensure_connected()
{
    if (s_connected) return true;
    s_connects++;
    void *mem = malloc(sizeof(ClientSession));
    s_conn = conn_t{};
    s_conn.session = new (mem) ClientSession(++s_conn_serial);
    uint8_t **bufs[] = { &s_conn.ws, &s_conn.rx, &s_conn.tf, &s_conn.sr, &s_conn.svc, &s_conn.env };
    for (uint8_t **b : bufs) *b = static_cast<uint8_t *>(malloc(16));
    s_conn.next_id = 1;
    s_connected = true;
    if (!open_subscription()) {
        disconnect("subscribe failed");
        return false;
    }
    return true;
}

#include "side_chat.inc"   /* the sliced session */

static bool call_busy(void) { return s_call; }

/* ---- Muse ---- */

/* The connection's latest /chat/subscribe. */
static const Request *subscription()
{
    for (auto r = s_requests.rbegin(); r != s_requests.rend(); ++r)
        if (r->conn == s_conn_serial && r->path == "/chat/subscribe") return &*r;
    return nullptr;
}
static std::string followed()
{
    const Request *r = subscription();
    CHECK(r && !r->reset && r->id == s_conn.sub_id);
    return r->body;
}
static std::string side_body(const char *sid) { return std::string("{\"session_id\":\"") + sid + "\"}"; }
static int subscriptions()
{
    int n = 0;
    for (auto &r : s_requests) n += r.path == "/chat/subscribe";
    return n;
}
/* The turn's chat request, as sent so far. */
static const Request *chat_request()
{
    for (auto r = s_requests.rbegin(); r != s_requests.rend(); ++r)
        if (r->path == "/chat/stream") return &*r;
    return nullptr;
}
/* The chat a request's body names: its session_id, "" for none (the main chat). */
static std::string named_chat(const Request *r)
{
    CHECK(r);
    size_t at = r->body.find("\"session_id\":\"");
    if (at == std::string::npos) return "";
    at += strlen("\"session_id\":\"");
    return r->body.substr(at, r->body.find('"', at) - at);
}

static bool frame(const DecodedServiceFrame &f) { return on_frame(f); }
static bool respond(int64_t id, int status, const char *body = "", bool end = true)
{
    DecodedServiceFrame f{};
    f.stream_id = id;
    f.kind = ServiceFrameKind::Response;
    f.response.status = status;
    f.response.body = ConstByteSpan(reinterpret_cast<const uint8_t *>(body), strlen(body));
    f.response.end_body = end;
    return frame(f);
}
/* Muse acknowledges the turn's message (POST /chat/stream answered whole). */
static bool ack(const char *message = "m-1")
{
    std::string body = std::string("{\"result\":{\"message_id\":\"") + message + "\"}}";
    return respond(s_turn.chat_id, 200, body.c_str());
}
static bool sent_seen()
{
    for (auto &e : s_events_seen) if (e.type == MUSE_CHAT_EV_SENT) return true;
    return false;
}
static const ev_t *last_error()
{
    for (auto e = s_events_seen.rbegin(); e != s_events_seen.rend(); ++e)
        if (e->type == MUSE_CHAT_EV_ERROR) return &*e;
    return nullptr;
}

static void setup()
{
    for (auto &s : s_streams) {
        s.line = static_cast<char *>(malloc(NDJSON_LINE_MAX));   /* as muse_chat_start() does, once */
        s.cap = NDJSON_LINE_MAX;
    }
    static uint8_t chunk[DICT_CHUNK_BYTES + 64], note[NOTE_PART_BYTES];
    s_turn.chunk = chunk;
    s_turn.note = note;
}

/* A voice note's turn, as a press starts one (CMD_BEGIN): its request is open, with its head, as the note records. */
static void note_turn(uint32_t gen)
{
    turn_begin(gen);
    CHECK(s_turn.phase == P_LISTEN && s_turn.chat_id);
}

/* The session task's pass between commands, as far as the subscription goes (chat_task()). */
static bool idle_pass() { return follow_chosen_chat(); }

static bool is_uuid4(const char *id)
{
    if (strlen(id) != 36 || id[14] != '4' || !strchr("89ab", id[19])) return false;
    for (int i = 0; i < 36; i++) {
        bool dash = i == 8 || i == 13 || i == 18 || i == 23;
        if (dash ? id[i] != '-' : !strchr("0123456789abcdef", id[i])) return false;
    }
    return true;
}

/* ---- Modes ---- */

/* A side chat deleted in the Muse app: its note is answered 404. Turns go to a fresh side chat, chosen without a store
 * on the session's own task (its stack is in PSRAM), and the note is sent again, there: the failure says so. */
static void deleted_side_chat()
{
    choose("old-side");
    CHECK(ensure_connected() && followed() == side_body("old-side"));
    note_turn(1);
    CHECK(named_chat(chat_request()) == "old-side");
    s_session_stores = 0;
    s_events_seen.clear();
    CHECK(respond(s_turn.chat_id, 404, "{\"detail\":\"Session not found\"}"));
    CHECK(s_session_stores == 0);                       /* nothing stored on this task */
    CHECK(strcmp(s_chosen, "old-side") && is_uuid4(s_chosen) && !strcmp(s_side, s_chosen));
    const ev_t *e = last_error();
    CHECK(e && e->fail == MUSE_CHAT_FAIL_RETRY);        /* kept and sent again, not dropped as refused */
    CHECK(s_turn.phase == P_IDLE && s_connected);
    /* The resend: its note names the new chat; Muse makes it with that message, so the subscription follows the main
     * chat until the ack, then the new chat, before the reply. */
    std::string fresh = s_chosen;
    CHECK(idle_pass());
    note_turn(2);
    CHECK(named_chat(chat_request()) == fresh);
    CHECK(followed() == "{}");
    s_events_seen.clear();
    CHECK(ack());
    CHECK(sent_seen() && followed() == side_body(fresh.c_str()));
}

/* A side chat chosen while a turn is on its way: that turn's reply is still followed on its own chat; the next turn
 * goes to the chat chosen, and the subscription follows it there. */
static void chosen_during_a_turn()
{
    choose("");
    CHECK(ensure_connected() && followed() == "{}");
    note_turn(1);
    choose("side-b");
    CHECK(idle_pass() && followed() == "{}");           /* a reply on its way keeps its chat */
    CHECK(ack() && followed() == "{}" && sent_seen());
    turn_finish();
    note_turn(2);
    CHECK(named_chat(chat_request()) == "side-b");
    CHECK(followed() == side_body("side-b"));           /* the turn's reply comes on the chat it goes to */
    CHECK(ack() && followed() == side_body("side-b"));
}

/* Chosen between turns, the subscription follows at once (Muse's own messages to that chat come there); not during a
 * call, until it's over. */
static void chosen_between_turns()
{
    choose("");
    CHECK(ensure_connected() && followed() == "{}");
    choose("side-c");
    CHECK(idle_pass() && followed() == side_body("side-c"));
    int subs = subscriptions(), connects = s_connects;
    s_call = true;
    choose("");
    CHECK(idle_pass() && followed() == side_body("side-c") && subscriptions() == subs);
    s_call = false;
    CHECK(idle_pass() && followed() == "{}" && subscriptions() == subs + 1);
    CHECK(s_connects == connects);                      /* the same connection: only the subscription moves */
    CHECK(idle_pass() && subscriptions() == subs + 1);  /* and only once */
}

/* A new side chat's first note is acknowledged, then the subscription that would follow it can't open: Muse has the
 * note, so the voice task hears it was sent before the connection goes (a note it never hears of goes again). */
static void ack_then_resubscribe_fails()
{
    choose("new-side");
    CHECK(ensure_connected());
    const Request *sub = subscription();
    CHECK(sub && sub->body == side_body("new-side"));
    CHECK(respond(s_conn.sub_id, 404, "{\"detail\":\"Not found\"}"));   /* not made yet: the main chat for now */
    CHECK(s_connected && followed() == "{}");
    note_turn(1);
    CHECK(named_chat(chat_request()) == "new-side");
    s_events_seen.clear();
    s_refuse_path = "/chat/subscribe";
    bool kept = ack();
    CHECK(sent_seen());
    CHECK(!kept);                                       /* the connection has to go */
}

/* A side chat Muse hasn't made: its subscription's 404 keeps the connection, on the main chat; the first note makes
 * it, and its ack moves the subscription there. A question from the main chat goes with the move. */
static void made_by_its_first_note()
{
    choose("fresh-side");
    CHECK(ensure_connected());
    CHECK(respond(s_conn.sub_id, 404, "{\"detail\":\"Not found\"}"));
    CHECK(s_connected && followed() == "{}");
    CHECK(idle_pass() && followed() == "{}");           /* still not made: no 404 again and again */
    note_turn(1);
    CHECK(named_chat(chat_request()) == "fresh-side" && followed() == "{}");
    s_options_cleared = 0;
    CHECK(ack() && followed() == side_body("fresh-side"));
    CHECK(s_options_cleared == 1);                      /* the main chat's question can't be answered from here */
}

/* A side chat Muse hasn't made, then a live call to it (Settings > Chat's chat, its admission's thread_id), whose
 * readiness names it: Muse has made it, so once the call is over the subscription follows it, on the same connection.
 * A call live on another chat makes nothing. */
static void made_by_a_call()
{
    choose("call-side");
    CHECK(ensure_connected());
    CHECK(respond(s_conn.sub_id, 404, "{\"detail\":\"Not found\"}"));
    CHECK(s_connected && followed() == "{}");
    int connects = s_connects;
    s_call = true;
    muse_session_call_thread_live("other-side");
    s_call = false;
    CHECK(idle_pass() && followed() == "{}");           /* still not made */
    int subs = subscriptions();
    s_call = true;
    muse_session_call_thread_live("call-side");
    CHECK(idle_pass() && followed() == "{}" && subscriptions() == subs);   /* not under the call */
    s_call = false;
    CHECK(idle_pass() && followed() == side_body("call-side") && subscriptions() == subs + 1);
    CHECK(s_connects == connects);
}

/* Typed turns (the console's) the same: a chat chosen during one is the next one's, and followed there. */
static void typed_turns()
{
    choose("");
    CHECK(ensure_connected() && followed() == "{}");
    text_begin("first");
    CHECK(s_turn.phase == P_WAIT_REPLY && named_chat(chat_request()) == "");
    choose("side-t");
    CHECK(idle_pass() && followed() == "{}");
    CHECK(ack() && followed() == "{}");
    turn_finish();
    text_begin("second");
    CHECK(s_turn.phase == P_WAIT_REPLY && named_chat(chat_request()) == "side-t");
    CHECK(followed() == side_body("side-t"));
}

int main(int argc, char **argv)
{
    CHECK(argc == 2);
    setup();
    switch (atoi(argv[1])) {
    case 0: deleted_side_chat(); break;
    case 1: chosen_during_a_turn(); break;
    case 2: chosen_between_turns(); break;
    case 3: ack_then_resubscribe_fails(); break;
    case 4: made_by_its_first_note(); break;
    case 5: typed_turns(); break;
    case 6: made_by_a_call(); break;
    default: CHECK(!"no such mode");
    }
    puts("ok");
    return 0;
}
