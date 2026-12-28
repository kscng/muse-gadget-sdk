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

import assert from "node:assert/strict";
import test from "node:test";
import { saveBackup } from "../flash-backup.js";

const MB = 1024 * 1024;
// A folder holding `files` (name -> bytes), and a loader whose flash block n is all n.
function fake(files = {}) {
  const disk = new Map(Object.entries(files).map(([name, bytes]) => [name, new Blob([bytes])]));
  const parts = [];
  const reads = [];
  let trailers = 0;
  const loader = {
    IS_STUB: true,
    async readFlash(offset, size) {
      assert.equal(reads.length, trailers);
      reads.push(offset);
      return new Uint8Array(size).fill(offset / 262144);
    },
    transport: { async read() { trailers++; return new Uint8Array(16); } },
  };
  const handle = (name) => ({
    name,
    async getFile() { return disk.get(name); },
    async createWritable() {
      parts.length = 0;   // what the last stream wrote
      return {
        async write(data) { parts.push(data); },
        async close() { disk.set(name, new Blob(parts)); },
        async abort() { parts.length = 0; },
      };
    },
  });
  const folder = {
    async getFileHandle(name, { create = false } = {}) {
      if (!disk.has(name)) {
        if (!create) throw Object.assign(new Error("not found"), { name: "NotFoundError" });
        disk.set(name, new Blob());
      }
      return handle(name);
    },
  };
  const run = (check = () => {}) => saveBackup(loader, MB, folder, "backup", check, () => {});
  return { loader, folder, disk, reads, parts, run };
}
const bytes = async (blob) => new Uint8Array(await blob.arrayBuffer());

test("consume each trailer, reopen the saved file, compare every block, never overwrite", async () => {
  const { reads, disk, run } = fake();
  assert.equal(await run(), "backup.bin");
  assert.equal(disk.get("backup.bin").size, MB);
  assert.deepEqual(reads, [0, 1, 2, 3, 0, 1, 2, 3].map((n) => n * 262144));
  const first = await bytes(disk.get("backup.bin"));
  assert.equal(await run(), "backup-2.bin");
  assert.deepEqual(await bytes(disk.get("backup.bin")), first);
});

test("a file already in the folder is never opened for writing: the backup gets a name of its own", async () => {
  const earlier = new Uint8Array(MB).fill(9);
  const { disk, run } = fake({ "backup.bin": earlier, "backup-2.bin": new Uint8Array(0) });
  assert.equal(await run(), "backup-3.bin");
  assert.deepEqual(await bytes(disk.get("backup.bin")), earlier);
  assert.equal(disk.get("backup-2.bin").size, 0);
  assert.equal(disk.get("backup-3.bin").size, MB);
});

test("stop on short USB frames, changed file, unsupported size or disconnected device", async () => {
  const { loader, run, folder, parts } = fake();
  await assert.rejects(saveBackup(loader, 0, folder, "backup"), /Unsupported/);
  loader.transport.read = async () => new Uint8Array(15);
  await assert.rejects(run(), /Incomplete/);
  assert.equal(parts.length, 0);
  // A file that turns up under the new name between the look and the create.
  const raced = fake();
  const getFileHandle = raced.folder.getFileHandle;
  raced.folder.getFileHandle = async (name, options) => {
    if (options?.create) raced.disk.set(name, new Blob([new Uint8Array(1)]));
    return getFileHandle(name, options);
  };
  await assert.rejects(raced.run(), /exists/);
  assert.equal(raced.disk.get("backup.bin").size, 1);
  const changed = fake();
  const getFile = changed.folder.getFileHandle;
  changed.folder.getFileHandle = async (...args) => {
    const handle = await getFile(...args);
    const file = handle.getFile;
    handle.getFile = async () => (await file()).size ? new Blob([new Uint8Array(MB)]) : file();
    return handle;
  };
  await assert.rejects(changed.run(), /differs/);
  const lost = fake();
  await assert.rejects(lost.run(() => { if (lost.reads.length > 1) throw Error("gone"); }), /gone/);
  assert.equal(lost.parts.length, 0);
});
