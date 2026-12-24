import assert from "node:assert/strict";
import test from "node:test";
import { createSseParser } from "./sse.ts";

test("parses events split across chunks with CRLF and LF delimiters", () => {
  const parser = createSseParser();
  assert.deepEqual(parser.push("event: text_del"), []);
  assert.deepEqual(parser.push('ta\r\ndata: {"delta":"Hel'), []);
  const frames = parser.push('lo"}\r\n\r\nevent: tool_started\ndata: {"tool":"search_restaurants"}\n\n');
  assert.equal(frames.length, 2);
  assert.equal(frames[0].event, "text_delta");
  assert.equal(frames[0].data, '{"delta":"Hello"}');
  assert.equal(frames[1].event, "tool_started");
  assert.equal(frames[1].data, '{"tool":"search_restaurants"}');
});

test("preserves event IDs, multi-line data, and ignores comment heartbeats", () => {
  const parser = createSseParser();
  const frames = parser.push(
    ": keep-alive\nid: 42\nevent: order_event\ndata: line1\ndata: line2\n\n"
  );
  assert.equal(frames.length, 1);
  assert.equal(frames[0].id, "42");
  assert.equal(frames[0].event, "order_event");
  assert.equal(frames[0].data, "line1\nline2");
});

test("flushes trailing frame cleanly on stream close", () => {
  const parser = createSseParser();
  assert.deepEqual(parser.push('event: turn_completed\ndata: {"ok":true}'), []);
  const flushed = parser.flush();
  assert.equal(flushed.length, 1);
  assert.equal(flushed[0].event, "turn_completed");
  assert.equal(flushed[0].data, '{"ok":true}');
});
