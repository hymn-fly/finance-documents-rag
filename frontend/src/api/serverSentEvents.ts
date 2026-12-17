export interface ServerSentEventFrame {
  event: string;
  data: string;
}

function parseServerSentEventFrame(frameText: string): ServerSentEventFrame | null {
  let eventName = "message";
  const dataLines: string[] = [];
  for (const line of frameText.split("\n")) {
    // Lines starting with ":" are comments (keep-alive pings).
    if (line.startsWith(":")) continue;
    const separatorIndex = line.indexOf(":");
    const field = separatorIndex === -1 ? line : line.slice(0, separatorIndex);
    const value = separatorIndex === -1 ? "" : line.slice(separatorIndex + 1).replace(/^ /, "");
    if (field === "event") eventName = value;
    if (field === "data") dataLines.push(value);
  }

  return dataLines.length ? { event: eventName, data: dataLines.join("\n") } : null;
}

/** Split a text/event-stream body into frames; a frame may arrive across several network chunks. */
export async function* readServerSentEvents(textChunks: AsyncIterable<string>): AsyncGenerator<ServerSentEventFrame> {
  let bufferedText = "";

  for await (const textChunk of textChunks) {
    bufferedText += textChunk.replace(/\r\n?/g, "\n");
    let frameEnd = bufferedText.indexOf("\n\n");
    while (frameEnd !== -1) {
      const frame = parseServerSentEventFrame(bufferedText.slice(0, frameEnd));
      bufferedText = bufferedText.slice(frameEnd + 2);
      if (frame) yield frame;
      frameEnd = bufferedText.indexOf("\n\n");
    }
  }

  // A body may end without the final blank line.
  const lastFrame = parseServerSentEventFrame(bufferedText.trim());
  if (lastFrame) yield lastFrame;
}
