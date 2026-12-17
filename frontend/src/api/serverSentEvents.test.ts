import { describe, expect, it } from "vitest";

import { readServerSentEvents } from "./serverSentEvents";

async function collectFrames(chunks: string[]) {
  async function* yieldChunks() {
    yield* chunks;
  }
  const frames = [];
  for await (const frame of readServerSentEvents(yieldChunks())) frames.push(frame);

  return frames;
}

describe("readServerSentEvents", () => {
  // 네트워크 조각 경계가 프레임 중간에 걸려도 이벤트 이름과 data 를 온전히 모으는지 확인한다.
  it("joins frames split across chunks", async () => {
    const frames = await collectFrames(['event: token\ndata: {"te', 'xt":"가"}\n', "\nevent: answer\ndata: {}\n\n"]);

    expect(frames).toEqual([
      { event: "token", data: '{"text":"가"}' },
      { event: "answer", data: "{}" },
    ]);
  });

  // 주석(keep-alive) 줄과 CRLF 줄바꿈을 무시하는지 확인한다.
  it("ignores comments and CRLF", async () => {
    const frames = await collectFrames([": ping\r\n\r\nevent: progress\r\ndata: {}\r\n\r\n"]);

    expect(frames).toEqual([{ event: "progress", data: "{}" }]);
  });
});
