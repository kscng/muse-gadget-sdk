// Copyright (c) Meta Platforms, Inc. and affiliates.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// The web flasher's text, in English (the default), Japanese and
// Brazilian Portuguese.
//
// index.html marks each piece of text with data-i18n="key" (its text) or
// data-i18n-label="key" (its aria-label); the scripts call t(key, params).
// "{name}" is a parameter. In board notes, **text** is bold and `text` is
// code. Everything is set as text, never as HTML.

export const STRINGS = Object.freeze({
  en: Object.freeze({
    "page.title": "Muse Gadget Web Flasher",
    "page.lede": "Flash the open source Muse Gadget firmware onto your ESP32 board, straight from Chrome or Edge on a desktop computer.",
    "page.noscript": "The web flasher needs JavaScript. Turn it on and use Chrome or Edge on a desktop computer.",

    "lang.label": "Language",

    "token.heading": "SDK token",
    "token.change": "Change",
    "token.clear": "Clear",
    "token.intro.before": "A gadget needs your SDK token to pair. Get it from ",
    "token.intro.after": " (Account > SDK tokens). It's sent to the gadget over USB after installing, and the gadget keeps it through updates.",
    "token.label": "SDK token",
    "token.invalid": "That isn't an SDK token. Copy it again from gadgets.muse.ai.",
    "token.remember": "Remember this token on this computer",
    "token.forgetSaved": "Forget saved token",
    "token.rememberNote": "Off unless you tick it. When it's on, the page saves the token in this browser's local storage once it reaches a gadget, unencrypted, so anyone who uses this browser profile on this computer can read it. Untick it or press Forget saved token to delete it.",

    "install.heading": "Install",
    "install.board": "Board",
    "install.allPorts": "Show all serial ports, not just this board's USB device",
    "install.noToken": "You haven't entered your SDK token yet. You can install without it, but the gadget can't pair until it has one.",
    "install.button": "Connect & install",
    "install.unsupported": "Your browser doesn't support Web Serial. Use Chrome or Edge on a desktop computer.",
    "install.notAllowed": "Web Serial needs a secure (https) connection.",
    "install.note": "Keep this tab in front while installing. Updating keeps your pairing, Wi-Fi settings and token. Once the firmware is written, the page checks the version the gadget runs, sends your token and says Done; then you set the gadget up in the Muse app.",
    "install.dialogLanguage": "",
    "install.holdsPort": "Device settings below is connected to a gadget. Disconnect it there to install.",
    "install.noManifest": "This page couldn't load the build for this board, so it can't install it. Reload the page to try again.",
    "install.noBoards": "This page couldn't load its list of boards, so it can't install. Reload the page to try again.",
    "install.dialogFailed": "The installer couldn't load, so this page can't install. Reload the page to try again.",
    "backup.label": "Back up flash before installing",
    "backup.note": "Choose a private folder outside synced folders. The backup goes into a new file there; no file already in it is replaced. It may contain passwords, pairing keys and recordings. Two full reads can take several minutes. Restore requires separate tools.",
    "backup.pick": "Choose folder",
    "backup.ready": "Folder selected. Connect to start the install.",
    "backup.empty": "Choose a folder to continue.",
    "backup.progress": "Saving and checking backup… {percent}%",
    "backup.saved": "Backup verified on this computer: {file}.",
    "backup.failed": "Backup unavailable or incomplete. No erase or write started. Close this dialog and choose a folder again.",
    "install.written": "Written. Checking the version on the gadget…",
    "install.checking": "Checking the version on the gadget…",
    "install.noVersion": "The firmware is written, but the gadget didn't report its version, so this can't confirm the update. Unplug the gadget, plug it back in, then use Check version under “Already installed?”.",
    "install.noVersionBecause": "The firmware is written, but this page couldn't check the gadget's version ({error}). Unplug the gadget, plug it back in, then use Check version under “Already installed?”.",
    "install.portNotClosed": "The firmware is written, but the installer's port didn't close, so this page couldn't check the version or send your token. Unplug the gadget, plug it back in, then use Check version and Send token to gadget under “Already installed?”.",
    "install.wrongVersion": "The update didn't take: the gadget reports {version}, not {expected}. Install again.",
    "install.wrongVersionUnknown": "The update didn't take: the gadget reports {version}, not this page's version. Install again.",
    "install.needToken": "Installed and checked: the gadget runs {version}. Now enter your SDK token in step 1, then send it under “Already installed?”.",
    "install.sendingToken": "The gadget runs {version}. Sending your SDK token…",
    "install.tokenFailed": "{version} is installed and checked, but your SDK token didn't go through: {error}",
    "install.done": "Done. The gadget runs {version} and restarts with your token; set it up in the Muse app.",

    "stop.cancelled": "Nothing was installed; your gadget still runs {version}.",
    "stop.cancelledUnknown": "Nothing was installed; your gadget still runs the firmware it had.",
    "stop.failed": "The update stopped before it finished. Nothing was installed; your gadget still runs {version}.",
    "stop.failedUnknown": "The update stopped before it finished. Nothing was installed; your gadget still runs the firmware it had.",
    "stop.erased": "The update stopped before it finished: the gadget was erased and nothing new was installed, so it won't start until you install again.",
    "stop.partial": "The update stopped before it finished: the new firmware is only partly written, so the gadget may not start. Keep it plugged in and install again.",

    "transfer.noTouch": "Don't unplug or touch the gadget until this says Done.",
    "transfer.wrist": "Take the gadget off your wrist and set it down first: moving it can wake it and stall the update.",

    "log.save": "Save log",
    "log.note": "Something went wrong? Save this page's log and attach it to your report. Your token shows only as its length and a fingerprint.",

    "token.sending": "Sending your SDK token to the gadget…",
    "token.sent": "Done. The gadget restarts with your token; set it up in the Muse app.",
    "token.openFailed": "Couldn't open the port ({error}). Close any other tab or program using it, or unplug the gadget and plug it back in, then try again.",
    "token.openDenied": "Couldn't open the port ({error}). Reload the page and try again.",
    "token.readFailed": "Couldn't read the port ({error}). Unplug the gadget, plug it back in and try again.",
    "token.disconnected": "Couldn't read the port: the connection dropped as soon as the port opened. Unplug the gadget, plug it back in and try again.",
    "token.unknownError": "unknown error",
    "token.storedStalled": "The gadget stored your token, but the serial port is stuck. Unplug the gadget to release it, then plug it back in and set it up in the Muse app.",
    "token.refusedStalled": "{error} The serial port is stuck too: unplug the gadget to release it, then plug it back in and try again.",
    "token.rejected": "The gadget says that isn't an SDK token.",
    "token.storeFailed": "The gadget couldn't store the token ({answer}).",
    "token.writeTimeout": "The serial write stalled. Unplug the gadget to release the port, then plug it back in and retry.",
    "version.writeTimeout": "The serial write stalled. Unplug the gadget to release the port, then plug it back in and retry.",
    "token.noAnswer": "The gadget didn't answer. Check it runs firmware from this page and you picked its console port. If it still doesn't answer, unplug it, plug it back in and try again.",
    "token.noAnswerTryOther": "The gadget didn't answer on this port. Some boards, such as the SenseCAP Watcher, show two serial ports with the same name: press Send token to gadget again and pick the other one (usually the higher-numbered). If neither answers, unplug the gadget, plug it back in and try again.",

    "already.summary": "Already installed? Send your token or check the version",
    "already.note": "For a gadget running firmware from this page. Pick its port when asked.",
    "already.send": "Send token to gadget",
    "already.checkVersion": "Check version",
    "already.holds": "Disconnect Device settings below first.",
    "already.needToken": "Enter your SDK token in step 1 first.",
    "port.pickFailed": "Couldn't open the port picker ({error}). Reload the page and try again; if it keeps happening, save the log and report it.",
    "port.stuck": "The gadget stopped taking data, so this page can't let go of its port. Unplug the gadget, plug it back in, then try again.",

    "version.asking": "Asking the gadget for its version…",
    "version.none": "The gadget didn't report its version. Check it runs firmware from this page and you picked its console port.",
    "version.openFailed": "Couldn't open the port ({error}). Close any other tab or program using it, then try again.",
    "version.openDenied": "Couldn't open the port ({error}). Reload the page and try again.",
    "version.readFailed": "Couldn't read the port ({error}). Unplug the gadget, plug it back in and try again.",
    "version.current": "This gadget runs {version}, the version this page installs for {board}.",
    "version.other": "This gadget runs {version}. This page installs {expected} for {board}.",
    "version.noBuild": "This gadget runs {version}. This page has no build for {board}.",
    "version.noBoards": "This gadget runs {version}. This page couldn't load its list of boards, so it can't tell whether that's the version it installs.",

    "settings.summary": "Device settings",
    "settings.intro": "Read a gadget's settings over USB and change them: screen and sound on boards with the Muse screen UI, and the \"Hey Muse\" wake word on boards that have one, running firmware from this page. Pick its port when asked. Nothing else on the gadget changes.",
    "settings.connect": "Connect to gadget",
    "settings.credentialSet": "Yes",
    "settings.credentialNotSet": "No",
    "settings.disconnect": "Disconnect",
    "settings.reload": "Reload",

    "setting.brightness": "Brightness",
    "setting.sleep": "Screen sleep",
    "setting.sleepUnit": "seconds; 0 keeps it on",
    "setting.volume": "Speaker volume",
    "setting.speaker": "Speaker",
    "setting.speakerOn": "On",
    "setting.mic_gain": "Microphone gain",
    "setting.wake_word": "Wake word",
    "setting.wake_wordOn": "Listen for \"Hey Muse\"",

    "settings.save": "Save changes",
    "settings.unsaved": "{count} unsaved",
    "settings.device": "{board} · {name} · firmware {fw} · Wi-Fi {wifi}",
    "settings.unknown": "unknown",
    "settings.all": "Everything the gadget reports",
    "settings.reading": "Reading the gadget's settings…",
    "settings.current": "These are the gadget's current settings.",
    "settings.saving": "Saving…",
    "settings.saved": "Saved. The gadget confirmed every change.",
    "settings.disconnected": "Disconnected.",
    "settings.unplugged": "The gadget was unplugged.",
    "settings.talkFailed": "Couldn't talk to the gadget. Check the cable and try again.",
    "settings.saveFailed": "{setting}: {error}",
    "settings.notSaved": "{setting}: couldn't save it.",

    "error.KEY": "This page can't change that setting.",
    "error.VALUE": "That value is out of range.",
    "error.STATUS": "The gadget's status didn't make sense. Reload to try again.",
    "error.OPEN": "Couldn't open the port ({error}). Close other serial monitors and try again.",
    "error.CONNECT_TIMEOUT": "The gadget didn't answer. Settings work on boards with the Muse screen UI running firmware from this page; check you picked its console port, or unplug it, plug it back in and try again.",
    "error.DISCONNECTED": "The gadget was unplugged. Connect it again.",
    "error.NOT_CONNECTED": "Connect the gadget first.",
    "error.TIMEOUT": "The gadget didn't answer. Reload to see its settings.",
    "error.REJECTED": "The gadget didn't accept that value.",
    "error.READBACK": "The gadget reports a different value. Reload to see its settings.",
    "error.CLOSED": "Disconnected.",
    "error.CLOSE": "Couldn't close the port ({error}). Unplug the gadget and plug it back in.",

    "status.board": "Board",
    "status.chat": "Chat over USB",
    "status.device.name": "Name",
    "status.device.fw": "Firmware",
    "status.device.battery": "Battery (%)",
    "status.device.wifi.on": "Wi-Fi on",
    "status.device.wifi.state": "Wi-Fi",
    "status.device.wifi.ssid": "Wi-Fi network",
    "status.device.wifi.ip": "IP address",
    "status.device.wifi.rssi": "Wi-Fi signal (dBm)",
    "status.device.hatch.host": "Muse host",
    "status.device.hatch.vm": "Muse VM",
    "status.device.hatch.token": "Has a Muse credential",
    "status.device.hatch.state": "Muse connection",
    "status.device.link.paired": "Paired",
    "status.device.link.state": "Link",
    "status.device.volume": "Speaker volume (%)",
    "status.device.speaker": "Speaker on",
    "status.device.mic_gain": "Microphone gain (dB)",
    "status.device.brightness": "Brightness (%)",
    "status.device.brightness_min": "Lowest brightness (%)",
    "status.device.sleep": "Screen sleep (seconds)",
    "status.device.last": "Last command",

    "flash.tooSmall": "This build needs {needed} MB of flash, but this board has {size} MB. Check you picked the right board; nothing was changed on it.",
    "flash.noMinimum": "The installer doesn't know how much flash this build needs, so nothing was changed on the board. Reload the page and install again.",
    "flash.invalidParts": "The firmware files do not match the install manifest or verification is unavailable. Reload the page and reconnect.",
    "flash.readbackFailed": "Firmware written, but the board did not return a checksum. Check the USB connection before trying again.",
    "flash.checksumMismatch": "The checksum on the board differs from the firmware. Reconnect in download mode and reinstall.",
    "flash.notErased": "The installer couldn't check this board's flash before erasing it, so it erased and wrote nothing. Unplug the board, plug it back in and install again.",

    "footer.boot.before": "Board not showing up? Some boards need you to hold ",
    "footer.boot.after": " while plugging in USB.",
    "footer.built.before": " Built from ",
    "footer.built.after": ".",
    "footer.built.unknown": "an unknown commit",

    "note.muse-waveshare-s3-175c": "Check that your board is the **1.75C (32 MB flash)** before installing. The 1.75 without the C has different wiring, and its USB port looks the same.",
    "note.muse-sensecap-watcher": "Pick the **second** USB Dual_Serial port, the one with the higher number; the first is the camera chip. Flashing is slow on this board, about 4 minutes; keep the tab in front. Muse overwrites the Watcher's factory data, which is unique to each device, so **back it up first** and don't erase the device: `esp32/tools/muse/paced_esptool.py --chip esp32s3 -p PORT read-flash 0x9000 0x32000 nvsfactory.bin`",
    "note.muse-aipi": "Muse replaces the AIPI's factory firmware. To go back to it later, back up the flash first: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL aipi-factory.bin`",
    "note.muse-m5stack-sticks3": "Out of the box the StickS3 runs UiFlow2, which turns off its USB serial port, so this page can't find it. For the first install, follow **M5Stack StickS3** in the SDK's `esp32/devices/README.md` to turn the port on and back up the flash, then install from here straight away: a restart boots UiFlow2 again. Updates after that need none of this.",
    "note.home-assistant-voice": "Muse replaces ESPHome on the ESP32-S3; the XMOS audio chip keeps its own firmware. To go back to ESPHome later, back up the flash first: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL voice-pe-factory.bin`",
    "note.muse-m5stack-stopwatch": "Muse replaces M5Stack's factory firmware. To go back to it later, back up the flash first: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL stopwatch-factory.bin`",
    "note.muse-m5stack-stickc-plus2": "Muse replaces M5Stack's factory firmware. To go back to it later, back up the flash first: `python -m esptool --chip esp32 -p PORT -b 230400 read-flash 0 0x800000 plus2.bin`",
    "note.muse-m5stack-core2": "For the **Core2 v1.0** only; the v1.1 has a different power chip and isn't supported. The sticker on the back says which you have. Muse replaces M5Stack's factory firmware, so back up the flash first: `python -m esptool --chip esp32 -p PORT -b 230400 read-flash 0 0x1000000 core2.bin`",
    "note.muse-waveshare-s3-175": "Check that your board is the **1.75 without the C** before installing. The 1.75C has different wiring, and its USB port looks the same.",
    "note.muse-waveshare-s3-216": "Muse replaces Waveshare's factory demo. To go back to it later, back up the flash first: `python -m esptool --chip esp32s3 -p PORT -b 921600 read-flash 0 0x1000000 waveshare-2.16-factory.bin`",
    "note.reterminal-sticky": "Flashing takes about 3 minutes; keep the tab in front. Muse replaces Seeed's factory firmware. To go back to it later, back up the flash first: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL sticky-factory.bin`",
    "note.muse-opengnd-sku01": "Muse keeps the S1's factory partitions, and this page never erases the S1. Back up the flash first, into a private folder outside any Git checkout: `BK=~/.local/share/muse-gadgets/backups && install -d -m 700 \"$BK\" && (umask 077; python -m esptool --chip esp32s3 -p PORT read-flash 0 0x1000000 \"$BK/opengnd-s1-backup.bin\")`",
  }),
  ja: Object.freeze({
    "page.title": "Muse Gadget Webフラッシャー",
    "page.lede": "オープンソースのMuse Gadgetファームウェアを、PCのChromeまたはEdgeから直接ESP32ボードに書き込みます。",
    "page.noscript": "このWebフラッシャーにはJavaScriptが必要です。JavaScriptを有効にし、PCのChromeまたはEdgeをご利用ください。",

    "lang.label": "表示言語",

    "token.heading": "SDKトークン",
    "token.change": "変更",
    "token.clear": "クリア",
    "token.intro.before": "実機のペアリングにはSDKトークンが必要です。",
    "token.intro.after": "（Account > SDK tokens）から取得してください。トークンはインストール後にUSB経由で実機へ送信され、ファームウェアを更新しても実機に保持されます。",
    "token.label": "SDKトークン",
    "token.invalid": "有効なSDKトークンではありません。gadgets.muse.ai からもう一度コピーしてください。",
    "token.remember": "このコンピューターにトークンを保存する",
    "token.forgetSaved": "保存したトークンを削除",
    "token.rememberNote": "チェックを入れない限りオフです。オンにすると、トークンが実機に届いた時点で、このブラウザのローカルストレージに暗号化せずに保存されます。そのため、このコンピューターでこのブラウザのプロファイルを使う人なら誰でも読み取れます。削除するには、チェックを外すか「保存したトークンを削除」を押してください。",

    "install.heading": "インストール",
    "install.board": "ボード",
    "install.allPorts": "このボードのUSBデバイスだけでなく、すべてのシリアルポートを表示する",
    "install.noToken": "SDKトークンがまだ入力されていません。トークンなしでもインストールできますが、トークンを設定するまで実機はペアリングできません。",
    "install.button": "接続してインストール",
    "install.unsupported": "お使いのブラウザはWeb Serialに対応していません。PCのChromeまたはEdgeをご利用ください。",
    "install.notAllowed": "Web Serialには安全な接続（https）が必要です。",
    "install.note": "インストール中はこのタブを前面に表示したままにしてください。更新してもペアリング情報、Wi-Fi設定、トークンは保持されます。ファームウェアの書き込みが終わると、このページが実機のバージョンを確認してトークンを送信し、「完了」と表示します。その後、Museアプリで実機をセットアップしてください。",
    "install.dialogLanguage": "インストーラーのウィンドウは英語で表示されます。",
    "install.holdsPort": "下の「デバイス設定」が実機に接続されています。インストールするには、そちらで切断してください。",
    "install.noManifest": "このボードのビルドを読み込めなかったため、インストールできません。ページを再読み込みして、もう一度お試しください。",
    "install.noBoards": "ボードの一覧を読み込めなかったため、インストールできません。ページを再読み込みして、もう一度お試しください。",
    "install.dialogFailed": "インストーラーを読み込めなかったため、このページではインストールできません。ページを再読み込みして、もう一度お試しください。",
    "backup.label": "インストール前にフラッシュをバックアップする",
    "backup.note": "同期されない非公開のフォルダーを選んでください。バックアップはその中の新しいファイルに保存され、既存のファイルが置き換えられることはありません。パスワード、ペアリングキー、録音が含まれる場合があります。全体を2回読み取るため数分かかります。復元には別のツールが必要です。",
    "backup.pick": "フォルダーを選択",
    "backup.ready": "フォルダーを選択しました。接続してインストールを開始してください。",
    "backup.empty": "続けるにはフォルダーを選択してください。",
    "backup.progress": "バックアップを保存・確認中… {percent}%",
    "backup.saved": "このコンピューターでバックアップを確認しました：{file}",
    "backup.failed": "バックアップを完了できませんでした。消去も書き込みも開始していません。ダイアログを閉じてフォルダーを選び直してください。",
    "install.written": "書き込みが終わりました。実機のバージョンを確認しています…",
    "install.checking": "実機のバージョンを確認しています…",
    "install.noVersion": "ファームウェアは書き込まれましたが、実機からバージョンの応答がなかったため、更新を確認できません。実機のUSBを抜き差ししてから、「インストール済みの場合」の「バージョンを確認」をお使いください。",
    "install.noVersionBecause": "ファームウェアは書き込まれましたが、このページで実機のバージョンを確認できませんでした（{error}）。実機のUSBを抜き差ししてから、「インストール済みの場合」の「バージョンを確認」をお使いください。",
    "install.portNotClosed": "ファームウェアは書き込まれましたが、インストーラーのポートが閉じなかったため、バージョンの確認とトークンの送信ができませんでした。実機のUSBを抜き差ししてから、「インストール済みの場合」の「バージョンを確認」と「実機にトークンを送信」をお使いください。",
    "install.wrongVersion": "更新が反映されていません。実機のバージョンは {version} で、{expected} ではありません。もう一度インストールしてください。",
    "install.wrongVersionUnknown": "更新が反映されていません。実機のバージョン {version} は、このページのバージョンと一致しません。もう一度インストールしてください。",
    "install.needToken": "インストールと確認が完了しました。実機は {version} で動作しています。ステップ1でSDKトークンを入力し、「インストール済みの場合」から送信してください。",
    "install.sendingToken": "実機は {version} で動作しています。SDKトークンを送信しています…",
    "install.tokenFailed": "{version} のインストールと確認は完了しましたが、SDKトークンを送信できませんでした：{error}",
    "install.done": "完了しました。実機は {version} で動作し、トークンを反映して再起動します。Museアプリでセットアップしてください。",

    "stop.cancelled": "何もインストールされていません。実機は引き続き {version} で動作しています。",
    "stop.cancelledUnknown": "何もインストールされていません。実機は引き続き以前のファームウェアで動作しています。",
    "stop.failed": "更新が途中で止まりました。何もインストールされていません。実機は引き続き {version} で動作しています。",
    "stop.failedUnknown": "更新が途中で止まりました。何もインストールされていません。実機は引き続き以前のファームウェアで動作しています。",
    "stop.erased": "更新が途中で止まりました。実機のフラッシュメモリは消去されましたが、新しいファームウェアはインストールされていません。もう一度インストールするまで実機は起動しません。",
    "stop.partial": "更新が途中で止まりました。新しいファームウェアは一部しか書き込まれていないため、実機が起動しない可能性があります。実機を接続したまま、もう一度インストールしてください。",

    "transfer.noTouch": "「完了」と表示されるまで、実機のUSBを抜いたり、実機に触れたりしないでください。",
    "transfer.wrist": "先に実機を手首から外して置いてください。動かすとスリープから復帰して、更新が止まることがあります。",

    "log.save": "ログを保存",
    "log.note": "問題が起きた場合は、このページのログを保存して報告に添付してください。トークンは長さとフィンガープリントだけが記録されます。",

    "token.sending": "SDKトークンを実機に送信しています…",
    "token.sent": "完了しました。実機はトークンを反映して再起動します。Museアプリでセットアップしてください。",
    "token.openFailed": "ポートを開けませんでした（{error}）。このポートを使っている他のタブやプログラムを閉じるか、実機のUSBを抜き差ししてから、もう一度お試しください。",
    "token.openDenied": "ポートを開けませんでした（{error}）。ページを再読み込みして、もう一度お試しください。",
    "token.readFailed": "ポートを読み取れませんでした（{error}）。実機のUSBを抜き差しして、もう一度お試しください。",
    "token.disconnected": "ポートを読み取れませんでした。ポートを開いた直後に接続が切れました。実機のUSBを抜き差しして、もう一度お試しください。",
    "token.unknownError": "不明なエラー",
    "token.storedStalled": "実機にトークンは保存されましたが、シリアルポートが止まっています。実機のUSBを抜いてポートを解放し、挿し直してからMuseアプリでセットアップしてください。",
    "token.refusedStalled": "{error}シリアルポートも止まっています。実機のUSBを抜いてポートを解放し、挿し直してからもう一度お試しください。",
    "token.rejected": "実機により、有効なSDKトークンではないと判定されました。",
    "token.storeFailed": "実機にトークンを保存できませんでした（{answer}）。",
    "token.writeTimeout": "シリアル書き込みが止まりました。実機のUSBを抜いてポートを解放し、挿し直してからやり直してください。",
    "version.writeTimeout": "シリアル書き込みが止まりました。実機のUSBを抜いてポートを解放し、挿し直してからやり直してください。",
    "token.noAnswer": "実機から応答がありませんでした。このページのファームウェアが動作していること、またコンソールポートを選択したことを確認してください。それでも応答しない場合は、USBを抜き差ししてやり直してください。",
    "token.noAnswerTryOther": "このポートでは実機から応答がありませんでした。SenseCAP Watcher など一部のボードには同じ名前のシリアルポートが2つあります。「実機にトークンを送信」をもう一度押して、もう一方のポート（通常は番号が大きい方）を選んでください。どちらも応答しない場合は、実機を抜き差ししてからやり直してください。",

    "already.summary": "インストール済みの場合：実機にトークンを送信、またはバージョンを確認",
    "already.note": "このページのファームウェアが動作している実機向けです。求められたら対象のポートを選択してください。",
    "already.send": "実機にトークンを送信",
    "already.checkVersion": "バージョンを確認",
    "already.holds": "先に下の「デバイス設定」で切断してください。",
    "already.needToken": "先にステップ1でSDKトークンを入力してください。",
    "port.pickFailed": "ポートの選択画面を開けませんでした（{error}）。ページを再読み込みしてもう一度お試しください。繰り返し起きる場合は、ログを保存して報告してください。",
    "port.stuck": "実機がデータを受け取らなくなったため、このページはそのポートを解放できません。実機のUSBを抜き差ししてから、もう一度お試しください。",

    "version.asking": "実機にバージョンを問い合わせています…",
    "version.none": "実機からバージョンの応答がありませんでした。このページのファームウェアが動作していること、またコンソールポートを選択したことを確認してください。",
    "version.openFailed": "ポートを開けませんでした（{error}）。このポートを使っている他のタブやプログラムを閉じて、もう一度お試しください。",
    "version.openDenied": "ポートを開けませんでした（{error}）。ページを再読み込みして、もう一度お試しください。",
    "version.readFailed": "ポートを読み取れませんでした（{error}）。実機のUSBを抜き差しして、もう一度お試しください。",
    "version.current": "この実機は {version} で動作しています。このページが{board}向けにインストールするバージョンと同じです。",
    "version.other": "この実機は {version} で動作しています。このページが{board}向けにインストールするのは {expected} です。",
    "version.noBuild": "この実機は {version} で動作しています。このページには{board}向けのビルドがありません。",
    "version.noBoards": "この実機は {version} で動作しています。ボードの一覧を読み込めなかったため、このページがインストールするバージョンかどうか確認できません。",

    "settings.summary": "デバイス設定",
    "settings.intro": "USB経由で実機の設定を読み取り、変更します。このページのファームウェアが動作する、Muse画面UI搭載ボードでは画面・音声設定、ウェイクワード搭載ボードでは「Hey Muse」ウェイクワードを変更できます。求められたら対象のポートを選択してください。実機のその他の設定やデータは変更されません。",
    "settings.connect": "USBで接続",
    "settings.credentialSet": "設定済み",
    "settings.credentialNotSet": "未設定",
    "settings.disconnect": "切断する",
    "settings.reload": "設定・Statusを読み直す",

    "setting.brightness": "明るさ",
    "setting.sleep": "自動消灯までの時間",
    "setting.sleepUnit": "秒（0で常時表示）",
    "setting.volume": "スピーカー音量",
    "setting.speaker": "スピーカー",
    "setting.speakerOn": "有効",
    "setting.mic_gain": "マイクゲイン",
    "setting.wake_word": "ウェイクワード",
    "setting.wake_wordOn": "「Hey Muse」を聞き取る",

    "settings.save": "変更を保存",
    "settings.unsaved": "{count}項目の変更が未保存です",
    "settings.device": "{board} · {name} · ファームウェア {fw} · Wi-Fi {wifi}",
    "settings.unknown": "不明",
    "settings.all": "デバイスの全Status",
    "settings.reading": "接続しています。実機の起動と設定の応答を待っています…",
    "settings.current": "現在の設定とStatusを読み込みました。",
    "settings.saving": "保存しています…",
    "settings.saved": "変更を実機に保存し、読み戻しを確認しました。",
    "settings.disconnected": "USB接続を終了しました。",
    "settings.unplugged": "USB接続が切れました。",
    "settings.talkFailed": "USB通信に失敗しました。接続を確認してやり直してください。",
    "settings.saveFailed": "{setting}の保存確認に失敗しました。{error}",
    "settings.notSaved": "{setting}の保存確認に失敗しました。",

    "error.KEY": "この設定には対応していません。",
    "error.VALUE": "設定値が範囲外です。",
    "error.STATUS": "MuseのStatus情報を確認できません。もう一度読み直してください。",
    "error.OPEN": "ポートを開けませんでした（{error}）。他のシリアルモニターを閉じてやり直してください。",
    "error.CONNECT_TIMEOUT": "実機から応答がありません。設定機能は、このページのファームウェアが動作するMuse画面UI搭載ボードで利用できます。コンソールポートを選択したか確認するか、USBを抜き差ししてやり直してください。",
    "error.DISCONNECTED": "USB接続が切れました。接続し直してください。",
    "error.NOT_CONNECTED": "USBで接続してください。",
    "error.TIMEOUT": "応答を確認できませんでした。実機の値を読み直してください。",
    "error.REJECTED": "実機が設定を受け付けませんでした。",
    "error.READBACK": "設定の読み戻し値が一致しません。実機の値を読み直してください。",
    "error.CLOSED": "USB接続を終了しました。",
    "error.CLOSE": "ポートを閉じられませんでした（{error}）。実機のUSBを抜き差ししてください。",

    "status.board": "ボード",
    "status.chat": "シリアルチャット対応",
    "status.device.name": "デバイス名",
    "status.device.fw": "ファームウェアのバージョン",
    "status.device.battery": "バッテリー残量（%）",
    "status.device.wifi.on": "Wi-Fi有効",
    "status.device.wifi.state": "Wi-Fi接続状態",
    "status.device.wifi.ssid": "Wi-FiのSSID",
    "status.device.wifi.ip": "IPアドレス",
    "status.device.wifi.rssi": "Wi-Fi電波強度（dBm）",
    "status.device.hatch.host": "Museホスト",
    "status.device.hatch.vm": "Muse VM",
    "status.device.hatch.token": "Muse認証情報の設定有無",
    "status.device.hatch.state": "Museセッションの状態",
    "status.device.link.paired": "Linkペアリング済み",
    "status.device.link.state": "Link接続状態",
    "status.device.volume": "スピーカー音量（%）",
    "status.device.speaker": "スピーカー有効",
    "status.device.mic_gain": "マイクゲイン（dB）",
    "status.device.brightness": "明るさ（%）",
    "status.device.brightness_min": "最低の明るさ（%）",
    "status.device.sleep": "自動消灯までの時間（秒）",
    "status.device.last": "直前のコマンド結果",

    "flash.tooSmall": "このビルドには {needed} MB のフラッシュメモリが必要ですが、このボードには {size} MB しかありません。正しいボードを選択したか確認してください。ボードの内容は変更されていません。",
    "flash.noMinimum": "このビルドに必要なフラッシュメモリの容量が分からないため、ボードの内容は変更されていません。ページを再読み込みして、もう一度インストールしてください。",
    "flash.invalidParts": "ファームウェアのファイルがマニフェストと一致しないか、検証できません。ページを再読み込みして再接続してください。",
    "flash.readbackFailed": "書き込み後にボードからチェックサムを取得できませんでした。USB 接続を確認してください。",
    "flash.checksumMismatch": "書き込んだファームウェアのチェックサムが一致しません。ダウンロードモードで再接続し、再インストールしてください。",
    "flash.notErased": "消去の前にこのボードのフラッシュメモリを確認できなかったため、消去も書き込みも行っていません。ボードのUSBを抜き差ししてから、もう一度インストールしてください。",

    "footer.boot.before": "ボードが表示されない場合：ボードによっては、",
    "footer.boot.after": " を押しながらUSBを接続する必要があります。",
    "footer.built.before": " ビルド元：",
    "footer.built.after": "",
    "footer.built.unknown": "不明なコミット",

    "note.muse-waveshare-s3-175c": "インストールする前に、お使いのボードが**1.75C（32 MBフラッシュ）**であることを確認してください。末尾にCが付かない1.75は配線が異なりますが、USBポートの見た目は同じです。",
    "note.muse-sensecap-watcher": "番号が大きい方の**2番目**の USB Dual_Serial ポートを選択してください（1番目はカメラチップ用です）。このボードへの書き込みには約4分かかります。タブを前面に表示したままにしてください。Museは各Watcherに固有の工場出荷時データを上書きするため、**必ず事前にバックアップを取り**、デバイスの消去（イレース）は行わないでください：`esp32/tools/muse/paced_esptool.py --chip esp32s3 -p PORT read-flash 0x9000 0x32000 nvsfactory.bin`",
    "note.muse-aipi": "MuseはAIPIの工場出荷時ファームウェアを上書きします。あとから元に戻せるよう、事前にフラッシュメモリをバックアップしてください：`python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL aipi-factory.bin`",
    "note.muse-m5stack-sticks3": "StickS3は出荷時にUiFlow2が動作しており、USBシリアルポートが無効になっているため、このページからは見つかりません。初回のインストールでは、SDKの`esp32/devices/README.md`にある**M5Stack StickS3**の手順に従ってポートを有効にし、フラッシュメモリをバックアップしてから、すぐにこのページでインストールしてください（再起動するとUiFlow2に戻ります）。2回目以降の更新では、この手順は不要です。",
    "note.home-assistant-voice": "MuseはESP32-S3上のESPHomeを上書きします。XMOSオーディオチップのファームウェアはそのまま残ります。あとからESPHomeに戻せるよう、事前にフラッシュメモリをバックアップしてください：`python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL voice-pe-factory.bin`",
    "note.muse-m5stack-stopwatch": "MuseはM5Stackの工場出荷時ファームウェアを上書きします。あとから元に戻せるよう、事前にフラッシュメモリをバックアップしてください：`python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL stopwatch-factory.bin`",
    "note.muse-m5stack-stickc-plus2": "MuseはM5Stackの工場出荷時ファームウェアを上書きします。あとから元に戻せるよう、事前にフラッシュメモリをバックアップしてください：`python -m esptool --chip esp32 -p PORT -b 230400 read-flash 0 0x800000 plus2.bin`",
    "note.muse-m5stack-core2": "**Core2 v1.0**専用です。v1.1は電源チップが異なるため対応していません。どちらかは背面のシールで確認できます。MuseはM5Stackの工場出荷時ファームウェアを上書きするため、事前にフラッシュメモリをバックアップしてください：`python -m esptool --chip esp32 -p PORT -b 230400 read-flash 0 0x1000000 core2.bin`",
    "note.muse-waveshare-s3-175": "インストールする前に、お使いのボードが**末尾にCが付かない1.75**であることを確認してください。1.75Cは配線が異なりますが、USBポートの見た目は同じです。",
    "note.muse-waveshare-s3-216": "MuseはWaveshareの工場出荷時デモを上書きします。あとから元に戻せるよう、事前にフラッシュメモリをバックアップしてください：`python -m esptool --chip esp32s3 -p PORT -b 921600 read-flash 0 0x1000000 waveshare-2.16-factory.bin`",
    "note.reterminal-sticky": "書き込みには約3分かかります。タブを前面に表示したままにしてください。MuseはSeeedの工場出荷時ファームウェアを上書きします。あとから元に戻せるよう、事前にフラッシュメモリをバックアップしてください：`python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL sticky-factory.bin`",
    "note.muse-opengnd-sku01": "MuseはS1の工場出荷時パーティションを残し、このページはS1を消去（イレース）しません。事前に、Gitのチェックアウトの外にある非公開フォルダへフラッシュメモリをバックアップしてください：`BK=~/.local/share/muse-gadgets/backups && install -d -m 700 \"$BK\" && (umask 077; python -m esptool --chip esp32s3 -p PORT read-flash 0 0x1000000 \"$BK/opengnd-s1-backup.bin\")`",
  }),
  "pt-BR": Object.freeze({
    "page.title": "Gravador web do Muse Gadget",
    "page.lede": "Grave o firmware de código aberto do Muse Gadget na sua placa ESP32, direto do Chrome ou do Edge no computador.",
    "page.noscript": "O gravador web precisa de JavaScript. Ative-o e use o Chrome ou o Edge no computador.",

    "lang.label": "Idioma",

    "token.heading": "Token do SDK",
    "token.change": "Mudar",
    "token.clear": "Limpar",
    "token.intro.before": "O gadget precisa do seu token do SDK para parear. Pegue o seu em ",
    "token.intro.after": " (Account > SDK tokens). Ele é enviado ao gadget pela USB depois da instalação, e o gadget o mantém nas atualizações.",
    "token.label": "Token do SDK",
    "token.invalid": "Isso não é um token do SDK. Copie-o de novo em gadgets.muse.ai.",
    "token.remember": "Lembrar este token neste computador",
    "token.forgetSaved": "Esquecer token salvo",
    "token.rememberNote": "Fica desligado até você marcar. Quando ligado, a página salva o token no armazenamento local deste navegador assim que ele chega a um gadget, sem criptografia. Por isso, qualquer pessoa que use este perfil do navegador neste computador pode lê-lo. Para apagá-lo, desmarque a opção ou clique em Esquecer token salvo.",

    "install.heading": "Instalar",
    "install.board": "Placa",
    "install.allPorts": "Mostrar todas as portas seriais, não só o dispositivo USB desta placa",
    "install.noToken": "Você ainda não informou seu token do SDK. Dá para instalar sem ele, mas o gadget só consegue parear depois de receber um.",
    "install.button": "Conectar e instalar",
    "install.unsupported": "Seu navegador não é compatível com Web Serial. Use o Chrome ou o Edge no computador.",
    "install.notAllowed": "O Web Serial precisa de uma conexão segura (https).",
    "install.note": "Mantenha esta aba em primeiro plano durante a instalação. A atualização mantém o pareamento, as configurações de Wi-Fi e o token. Depois de gravar o firmware, a página confere a versão que está no gadget, envia seu token e mostra Concluído; aí é só configurar o gadget no app Muse.",
    "install.dialogLanguage": "A janela do instalador aparece em inglês.",
    "install.holdsPort": "As Configurações do dispositivo, abaixo, estão conectadas a um gadget. Desconecte-o ali para instalar.",
    "install.noManifest": "Esta página não conseguiu carregar o firmware desta placa, por isso não pode instalá-lo. Recarregue a página para tentar de novo.",
    "install.noBoards": "Esta página não conseguiu carregar a lista de placas, por isso não pode instalar. Recarregue a página para tentar de novo.",
    "install.dialogFailed": "O instalador não carregou, por isso esta página não pode instalar. Recarregue a página para tentar de novo.",
    "backup.label": "Fazer backup da memória flash antes de instalar",
    "backup.note": "Escolha uma pasta privada, fora de pastas sincronizadas. O backup vai para um arquivo novo nela; nenhum arquivo existente é substituído. Ele pode conter senhas, chaves de pareamento e gravações. As duas leituras completas podem levar vários minutos. Para restaurar, é preciso usar outras ferramentas.",
    "backup.pick": "Escolher pasta",
    "backup.ready": "Pasta escolhida. Conecte para começar a instalação.",
    "backup.empty": "Escolha uma pasta para continuar.",
    "backup.progress": "Salvando e conferindo o backup… {percent}%",
    "backup.saved": "Backup conferido neste computador: {file}.",
    "backup.failed": "O backup não está disponível ou ficou incompleto. Nada foi apagado nem gravado. Feche esta janela e escolha uma pasta de novo.",
    "install.written": "Gravado. Conferindo a versão no gadget…",
    "install.checking": "Conferindo a versão no gadget…",
    "install.noVersion": "O firmware foi gravado, mas o gadget não informou a versão, então não dá para confirmar a atualização. Desconecte o gadget, conecte-o de novo e use Conferir versão em “Já instalou?”.",
    "install.noVersionBecause": "O firmware foi gravado, mas esta página não conseguiu conferir a versão do gadget ({error}). Desconecte o gadget, conecte-o de novo e use Conferir versão em “Já instalou?”.",
    "install.portNotClosed": "O firmware foi gravado, mas a porta do instalador não fechou, então esta página não conseguiu conferir a versão nem enviar seu token. Desconecte o gadget, conecte-o de novo e use Conferir versão e Enviar token ao gadget em “Já instalou?”.",
    "install.wrongVersion": "A atualização não funcionou: o gadget informa a versão {version}, não a {expected}. Instale de novo.",
    "install.wrongVersionUnknown": "A atualização não funcionou: o gadget informa a versão {version}, não a desta página. Instale de novo.",
    "install.needToken": "Instalado e conferido: o gadget está com a versão {version}. Agora informe seu token do SDK na etapa 1 e envie-o em “Já instalou?”.",
    "install.sendingToken": "O gadget está com a versão {version}. Enviando seu token do SDK…",
    "install.tokenFailed": "A versão {version} foi instalada e conferida, mas o envio do seu token do SDK falhou: {error}",
    "install.done": "Concluído. O gadget está com a versão {version} e vai reiniciar com seu token; configure-o no app Muse.",

    "stop.cancelled": "Nada foi instalado; seu gadget continua com a versão {version}.",
    "stop.cancelledUnknown": "Nada foi instalado; seu gadget continua com o firmware que já tinha.",
    "stop.failed": "A atualização parou antes de terminar. Nada foi instalado; seu gadget continua com a versão {version}.",
    "stop.failedUnknown": "A atualização parou antes de terminar. Nada foi instalado; seu gadget continua com o firmware que já tinha.",
    "stop.erased": "A atualização parou antes de terminar: o gadget foi apagado e nada novo foi instalado, então ele não vai iniciar até você instalar de novo.",
    "stop.partial": "A atualização parou antes de terminar: o novo firmware foi gravado só em parte, então o gadget pode não iniciar. Mantenha-o conectado e instale de novo.",

    "transfer.noTouch": "Não desconecte nem toque no gadget até aparecer Concluído.",
    "transfer.wrist": "Antes, tire o gadget do pulso e deixe-o parado: o movimento pode ativá-lo e travar a atualização.",

    "log.save": "Salvar log",
    "log.note": "Algo deu errado? Salve o log desta página e anexe-o ao seu relato. Do seu token, aparecem só o tamanho e uma impressão digital.",

    "token.sending": "Enviando seu token do SDK ao gadget…",
    "token.sent": "Concluído. O gadget vai reiniciar com seu token; configure-o no app Muse.",
    "token.openFailed": "Não foi possível abrir a porta ({error}). Feche qualquer outra aba ou programa que a esteja usando, ou desconecte o gadget e conecte-o de novo, e tente outra vez.",
    "token.openDenied": "Não foi possível abrir a porta ({error}). Recarregue a página e tente de novo.",
    "token.readFailed": "Não foi possível ler a porta ({error}). Desconecte o gadget, conecte-o de novo e tente outra vez.",
    "token.disconnected": "Não foi possível ler a porta: a conexão caiu assim que ela abriu. Desconecte o gadget, conecte-o de novo e tente outra vez.",
    "token.unknownError": "erro desconhecido",
    "token.storedStalled": "O gadget salvou seu token, mas a porta serial travou. Desconecte o gadget para liberá-la, conecte-o de novo e configure-o no app Muse.",
    "token.refusedStalled": "{error} A porta serial também travou: desconecte o gadget para liberá-la, conecte-o de novo e tente outra vez.",
    "token.rejected": "O gadget diz que isso não é um token do SDK.",
    "token.storeFailed": "O gadget não conseguiu salvar o token ({answer}).",
    "token.writeTimeout": "A gravação na porta serial travou. Desconecte o gadget para liberar a porta, conecte-o de novo e tente outra vez.",
    "version.writeTimeout": "A gravação na porta serial travou. Desconecte o gadget para liberar a porta, conecte-o de novo e tente outra vez.",
    "token.noAnswer": "O gadget não respondeu. Confira se ele usa um firmware desta página e se você escolheu a porta de console dele. Se ainda assim ele não responder, desconecte-o, conecte-o de novo e tente outra vez.",
    "token.noAnswerTryOther": "O gadget não respondeu nesta porta. Algumas placas, como o SenseCAP Watcher, mostram duas portas seriais com o mesmo nome: clique de novo em Enviar token ao gadget e escolha a outra (geralmente a de número maior). Se nenhuma responder, desconecte o gadget, conecte-o de novo e tente outra vez.",

    "already.summary": "Já instalou? Envie seu token ou confira a versão",
    "already.note": "Para gadgets com um firmware desta página. Escolha a porta do gadget quando for pedido.",
    "already.send": "Enviar token ao gadget",
    "already.checkVersion": "Conferir versão",
    "already.holds": "Primeiro, desconecte as Configurações do dispositivo, abaixo.",
    "already.needToken": "Primeiro, informe seu token do SDK na etapa 1.",
    "port.pickFailed": "Não foi possível abrir a lista de portas ({error}). Recarregue a página e tente de novo; se continuar acontecendo, salve o log e relate o problema.",
    "port.stuck": "O gadget parou de receber dados, então esta página não consegue liberar a porta dele. Desconecte o gadget, conecte-o de novo e tente outra vez.",

    "version.asking": "Perguntando a versão ao gadget…",
    "version.none": "O gadget não informou a versão. Confira se ele usa um firmware desta página e se você escolheu a porta de console dele.",
    "version.openFailed": "Não foi possível abrir a porta ({error}). Feche qualquer outra aba ou programa que a esteja usando e tente de novo.",
    "version.openDenied": "Não foi possível abrir a porta ({error}). Recarregue a página e tente de novo.",
    "version.readFailed": "Não foi possível ler a porta ({error}). Desconecte o gadget, conecte-o de novo e tente outra vez.",
    "version.current": "Este gadget está com a versão {version}, a mesma que esta página instala para {board}.",
    "version.other": "Este gadget está com a versão {version}. Esta página instala a {expected} para {board}.",
    "version.noBuild": "Este gadget está com a versão {version}. Esta página não tem firmware para {board}.",
    "version.noBoards": "Este gadget está com a versão {version}. Esta página não conseguiu carregar a lista de placas, então não sabe dizer se é a versão que ela instala.",

    "settings.summary": "Configurações do dispositivo",
    "settings.intro": "Leia e altere as configurações de um gadget pela USB: tela e som nas placas com a interface de tela do Muse, e a palavra de ativação \"Hey Muse\" nas placas que a têm, com um firmware desta página. Escolha a porta do gadget quando for pedido. Nada mais muda no gadget.",
    "settings.connect": "Conectar ao gadget",
    "settings.credentialSet": "Sim",
    "settings.credentialNotSet": "Não",
    "settings.disconnect": "Desconectar",
    "settings.reload": "Recarregar",

    "setting.brightness": "Brilho",
    "setting.sleep": "Repouso da tela",
    "setting.sleepUnit": "segundos; 0 mantém a tela ligada",
    "setting.volume": "Volume do alto-falante",
    "setting.speaker": "Alto-falante",
    "setting.speakerOn": "Ligado",
    "setting.mic_gain": "Ganho do microfone",
    "setting.wake_word": "Palavra de ativação",
    "setting.wake_wordOn": "Ouvir \"Hey Muse\"",

    "settings.save": "Salvar alterações",
    "settings.unsaved": "Não salvas: {count}",
    "settings.device": "{board} · {name} · firmware {fw} · Wi-Fi {wifi}",
    "settings.unknown": "desconhecido",
    "settings.all": "Tudo o que o gadget informa",
    "settings.reading": "Lendo as configurações do gadget…",
    "settings.current": "Estas são as configurações atuais do gadget.",
    "settings.saving": "Salvando…",
    "settings.saved": "Salvo. O gadget confirmou todas as alterações.",
    "settings.disconnected": "Desconectado.",
    "settings.unplugged": "O gadget foi desconectado da USB.",
    "settings.talkFailed": "Não foi possível falar com o gadget. Confira o cabo e tente de novo.",
    "settings.saveFailed": "{setting}: {error}",
    "settings.notSaved": "{setting}: não foi possível salvar.",

    "error.KEY": "Esta página não pode mudar essa configuração.",
    "error.VALUE": "Esse valor está fora do intervalo permitido.",
    "error.STATUS": "Não foi possível entender o status do gadget. Recarregue para tentar de novo.",
    "error.OPEN": "Não foi possível abrir a porta ({error}). Feche outros monitores seriais e tente de novo.",
    "error.CONNECT_TIMEOUT": "O gadget não respondeu. As configurações funcionam em placas com a interface de tela do Muse e um firmware desta página; confira se você escolheu a porta de console dele, ou desconecte-o, conecte-o de novo e tente outra vez.",
    "error.DISCONNECTED": "O gadget foi desconectado da USB. Conecte-o de novo.",
    "error.NOT_CONNECTED": "Primeiro, conecte o gadget.",
    "error.TIMEOUT": "O gadget não respondeu. Recarregue para ver as configurações dele.",
    "error.REJECTED": "O gadget não aceitou esse valor.",
    "error.READBACK": "O gadget informa um valor diferente. Recarregue para ver as configurações dele.",
    "error.CLOSED": "Desconectado.",
    "error.CLOSE": "Não foi possível fechar a porta ({error}). Desconecte o gadget e conecte-o de novo.",

    "status.board": "Placa",
    "status.chat": "Chat pela USB",
    "status.device.name": "Nome",
    "status.device.fw": "Firmware",
    "status.device.battery": "Bateria (%)",
    "status.device.wifi.on": "Wi-Fi ligado",
    "status.device.wifi.state": "Wi-Fi",
    "status.device.wifi.ssid": "Rede Wi-Fi",
    "status.device.wifi.ip": "Endereço IP",
    "status.device.wifi.rssi": "Sinal do Wi-Fi (dBm)",
    "status.device.hatch.host": "Host do Muse",
    "status.device.hatch.vm": "VM do Muse",
    "status.device.hatch.token": "Tem credencial do Muse",
    "status.device.hatch.state": "Conexão com o Muse",
    "status.device.link.paired": "Pareado",
    "status.device.link.state": "Link",
    "status.device.volume": "Volume do alto-falante (%)",
    "status.device.speaker": "Alto-falante ligado",
    "status.device.mic_gain": "Ganho do microfone (dB)",
    "status.device.brightness": "Brilho (%)",
    "status.device.brightness_min": "Brilho mínimo (%)",
    "status.device.sleep": "Repouso da tela (segundos)",
    "status.device.last": "Último comando",

    "flash.tooSmall": "Este firmware precisa de {needed} MB de memória flash, mas esta placa tem {size} MB. Confira se você escolheu a placa certa; nada foi alterado nela.",
    "flash.noMinimum": "O instalador não sabe de quanta memória flash este firmware precisa, então nada foi alterado na placa. Recarregue a página e instale de novo.",
    "flash.invalidParts": "Os arquivos do firmware não correspondem ao manifesto de instalação, ou a verificação não está disponível. Recarregue a página e conecte de novo.",
    "flash.readbackFailed": "O firmware foi gravado, mas a placa não devolveu a soma de verificação. Confira a conexão USB antes de tentar de novo.",
    "flash.checksumMismatch": "A soma de verificação na placa é diferente da do firmware. Conecte de novo em modo de download e reinstale.",
    "flash.notErased": "O instalador não conseguiu conferir a memória flash desta placa antes de apagá-la, então não apagou nem gravou nada. Desconecte a placa, conecte-a de novo e instale outra vez.",

    "footer.boot.before": "A placa não aparece? Em algumas, é preciso segurar ",
    "footer.boot.after": " ao conectar o cabo USB.",
    "footer.built.before": " Gerado a partir de ",
    "footer.built.after": ".",
    "footer.built.unknown": "um commit desconhecido",

    "note.muse-waveshare-s3-175c": "Antes de instalar, confira se a sua placa é a **1.75C (flash de 32 MB)**. A 1.75 sem o C tem ligações diferentes, e a porta USB dela parece igual.",
    "note.muse-sensecap-watcher": "Escolha a **segunda** porta USB Dual_Serial, a de número maior; a primeira é do chip da câmera. A gravação é lenta nesta placa, cerca de 4 minutos; mantenha a aba em primeiro plano. O Muse substitui os dados de fábrica do Watcher, que são únicos de cada aparelho, então **faça backup deles antes** e não apague o dispositivo: `esp32/tools/muse/paced_esptool.py --chip esp32s3 -p PORT read-flash 0x9000 0x32000 nvsfactory.bin`",
    "note.muse-aipi": "O Muse substitui o firmware de fábrica do AIPI. Para poder voltar a ele depois, faça antes um backup da memória flash: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL aipi-factory.bin`",
    "note.muse-m5stack-sticks3": "O StickS3 vem de fábrica com o UiFlow2, que desliga a porta serial USB, então esta página não consegue encontrá-lo. Na primeira instalação, siga **M5Stack StickS3** no `esp32/devices/README.md` do SDK para ligar a porta e fazer backup da memória flash, e instale por aqui logo em seguida: se ele reiniciar, volta para o UiFlow2. As atualizações seguintes não precisam de nada disso.",
    "note.home-assistant-voice": "O Muse substitui o ESPHome no ESP32-S3; o chip de áudio XMOS mantém o próprio firmware. Para poder voltar ao ESPHome depois, faça antes um backup da memória flash: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL voice-pe-factory.bin`",
    "note.muse-m5stack-stopwatch": "O Muse substitui o firmware de fábrica da M5Stack. Para poder voltar a ele depois, faça antes um backup da memória flash: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL stopwatch-factory.bin`",
    "note.muse-m5stack-stickc-plus2": "O Muse substitui o firmware de fábrica da M5Stack. Para poder voltar a ele depois, faça antes um backup da memória flash: `python -m esptool --chip esp32 -p PORT -b 230400 read-flash 0 0x800000 plus2.bin`",
    "note.muse-m5stack-core2": "Só para o **Core2 v1.0**; o v1.1 tem outro chip de energia e não é compatível. O adesivo atrás mostra qual é o seu. O Muse substitui o firmware de fábrica da M5Stack, então faça antes um backup da memória flash: `python -m esptool --chip esp32 -p PORT -b 230400 read-flash 0 0x1000000 core2.bin`",
    "note.muse-waveshare-s3-175": "Antes de instalar, confira se a sua placa é a **1.75 sem o C**. A 1.75C tem ligações diferentes, e a porta USB dela parece igual.",
    "note.muse-waveshare-s3-216": "O Muse substitui a demonstração de fábrica da Waveshare. Para poder voltar a ela depois, faça antes um backup da memória flash: `python -m esptool --chip esp32s3 -p PORT -b 921600 read-flash 0 0x1000000 waveshare-2.16-factory.bin`",
    "note.reterminal-sticky": "A gravação leva cerca de 3 minutos; mantenha a aba em primeiro plano. O Muse substitui o firmware de fábrica da Seeed. Para poder voltar a ele depois, faça antes um backup da memória flash: `python -m esptool --chip esp32s3 -p PORT read-flash 0 ALL sticky-factory.bin`",
    "note.muse-opengnd-sku01": "O Muse mantém as partições de fábrica do S1, e esta página nunca apaga o S1. Faça antes um backup da memória flash em uma pasta privada, fora de qualquer repositório Git: `BK=~/.local/share/muse-gadgets/backups && install -d -m 700 \"$BK\" && (umask 077; python -m esptool --chip esp32s3 -p PORT read-flash 0 0x1000000 \"$BK/opengnd-s1-backup.bin\")`",
  }),
});

export const LANGUAGES = Object.freeze(Object.keys(STRINGS));
export const STORAGE_KEY = "muse-flasher-language";

let current = "en";
export const language = () => current;
export const hasString = (key) => Object.hasOwn(STRINGS.en, key);

// Something to show now and draw again in another language later.
// Parameters can be messages too; anything else shows as it is.
export const message = (key, params = {}) => ({ key, params });

const isMessage = (value) => value !== null && typeof value === "object" && typeof value.key === "string";

// A message, an Error or a plain string, as text in the current language;
// a list of them as sentences in a row.
export function render(value) {
  if (Array.isArray(value)) return value.map(render).filter(Boolean).join(current === "ja" ? "" : " ");
  if (isMessage(value)) return t(value.key, value.params);
  if (value instanceof Error) return value.message;
  return value == null ? "" : String(value);
}

export function t(key, params = {}) {
  const table = STRINGS[current];
  const text = Object.hasOwn(table, key) ? table[key] : hasString(key) ? STRINGS.en[key] : key;
  return text.replace(/\{(\w+)\}/g, (all, name) => (Object.hasOwn(params, name) ? render(params[name]) : all));
}

// An Error whose message follows the page's language.
export class LocalizedError extends Error {
  constructor(key, params = {}) {
    super();
    this.i18n = message(key, params);
  }

  get message() {
    return t(this.i18n.key, this.i18n.params);
  }
}

// The saved choice, else the browser's first language until one is made.
export function initLanguage({ storage, languages = [] } = {}) {
  let saved = null;
  try {
    saved = storage?.getItem(STORAGE_KEY) ?? null;
  } catch {}
  const first = languages[0] ?? "";
  current = LANGUAGES.includes(saved) ? saved : /^ja\b/i.test(first) ? "ja" : /^pt\b/i.test(first) ? "pt-BR" : "en";
  return current;
}

export function setLanguage(lang, { storage } = {}) {
  if (!LANGUAGES.includes(lang)) return current;
  current = lang;
  try {
    storage?.setItem(STORAGE_KEY, lang);
  } catch {}
  return current;
}

// Sets the page's language and every marked element's text.
export function translatePage(doc) {
  doc.documentElement.lang = current;
  doc.title = t("page.title");
  for (const el of doc.querySelectorAll("[data-i18n]")) el.textContent = t(el.dataset.i18n);
  for (const el of doc.querySelectorAll("[data-i18n-label]")) el.setAttribute("aria-label", t(el.dataset.i18nLabel));
  for (const el of doc.querySelectorAll("[data-lang]")) el.setAttribute("aria-pressed", String(el.dataset.lang === current));
}

// Text with **bold** and `code` (board notes), built as elements.
export function renderRich(el, text) {
  const doc = el.ownerDocument;
  el.replaceChildren(
    ...text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).filter(Boolean).map((part) => {
      const tag = /^\*\*[^*]+\*\*$/.test(part) ? "strong" : /^`[^`]+`$/.test(part) ? "code" : null;
      if (!tag) return doc.createTextNode(part);
      const node = doc.createElement(tag);
      node.textContent = tag === "strong" ? part.slice(2, -2) : part.slice(1, -1);
      return node;
    }),
  );
}
