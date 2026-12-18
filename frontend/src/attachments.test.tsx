import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, type Attachment } from "./api";
import { AttachableComposer } from "./components/Attachments";

afterEach(() => vi.restoreAllMocks());

const ready = (id: string, name: string): Attachment => ({
  attachment_id: id, filename: name, file_type: name.split(".").pop() ?? "", size_bytes: 10,
  status: "ready", reason: "", message: "", pages: null, chunks: 1, ocr: false, ocr_confidence: null, process_ms: 5,
});

function setup(conversationId: string | null = "c1") {
  const ensure = vi.fn(async () => "new1");
  render(<AttachableComposer conversationId={conversationId} ensureConversation={ensure} value="" onChange={() => {}}
    onSubmit={() => {}} onStop={() => {}} busy={false} />);
  return ensure;
}

describe("Phase 10 attachments", () => {
  it("uploads a picked file, shows a ready chip and removes it on the server", async () => {
    vi.spyOn(api, "attachments").mockResolvedValue([]);
    const up = vi.spyOn(api, "uploadAttachment").mockResolvedValue(ready("a1", "note.txt"));
    const del = vi.spyOn(api, "deleteAttachment").mockResolvedValue(undefined);
    setup();
    await userEvent.upload(screen.getByTestId("attach-input"), new File(["hello"], "note.txt", { type: "text/plain" }));
    expect(up).toHaveBeenCalledWith("c1", expect.any(File));
    expect(await screen.findByText("note.txt")).toBeInTheDocument();
    expect(screen.getByText("TXT")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove note.txt" }));
    expect(del).toHaveBeenCalledWith("c1", "a1");
    await waitFor(() => expect(screen.queryByText("note.txt")).toBeNull());
  });

  it("shows the server's rejection message and offers retry only for transient failures", async () => {
    vi.spyOn(api, "attachments").mockResolvedValue([]);
    vi.spyOn(api, "uploadAttachment").mockResolvedValue({
      ...ready("a2", "x.exe"), status: "rejected", reason: "unsupported_type", message: "This file type is not supported.",
    });
    setup();
    await userEvent.upload(screen.getByTestId("attach-input"), new File(["MZ"], "x.pdf"));
    expect(await screen.findByText("This file type is not supported.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Retry/ })).toBeNull();
  });

  it("creates one conversation for the first attachment of a new chat", async () => {
    vi.spyOn(api, "attachments").mockResolvedValue([]);
    const up = vi.spyOn(api, "uploadAttachment").mockResolvedValue(ready("a3", "r.png"));
    const ensure = setup(null);
    await userEvent.upload(screen.getByTestId("attach-input"), new File(["x"], "r.txt"));
    await waitFor(() => expect(up).toHaveBeenCalledWith("new1", expect.any(File)));
    expect(ensure).toHaveBeenCalledTimes(1);
  });

  it("lists existing attachments of the conversation and has an accessible attach button", async () => {
    vi.spyOn(api, "attachments").mockResolvedValue([ready("a4", "policy.pdf")]);
    setup();
    expect(await screen.findByText("policy.pdf")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Attach files" })).toBeEnabled();
  });
});
