import { useState } from "react";
import { Archive, ArchiveRestore, MessageSquarePlus, Trash2, X } from "lucide-react";
import { useWorkspace } from "../state/workspace";

interface ChatsDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function ChatsDrawer({ open, onClose }: ChatsDrawerProps) {
  const {
    threads,
    activeThreadId,
    startNewChat,
    selectThread,
    toggleArchiveThread,
    deleteThreadFrontendOnly,
  } = useWorkspace();

  const [tab, setTab] = useState<"recent" | "archived">("recent");

  if (!open) return null;

  const visible = threads.filter((t) =>
    tab === "archived" ? t.archived : !t.archived
  );

  return (
    <div
      className="fixed inset-0 z-40 flex justify-start bg-[#1C1C18]/35"
      role="dialog"
      aria-modal="true"
      aria-label="Chat history"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-sm flex-col border-r border-[#DFC0B7] bg-[#FDF9F3] shadow-xl">
        <div className="flex items-center justify-between border-b border-[#DFC0B7]/75 bg-white px-5 py-4">
          <div>
            <h2 className="font-editorial text-base font-semibold text-[#1C1C18]">
              Chats
            </h2>
            <p className="text-[11px] text-[#58423B]">
              Deleting a chat removes it here only — your order preferences stay saved.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close chats"
            className="rounded-full p-2 text-[#58423B] hover:bg-[#F1EDE7]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="border-b border-[#DFC0B7]/65 bg-[#F7F3ED] px-4 py-3">
          <button
            type="button"
            onClick={() => {
              void startNewChat();
              onClose();
            }}
            className="inline-flex w-full items-center justify-center gap-2 rounded-full bg-[#972B07] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#B8431F]"
          >
            <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
            New Chat
          </button>

          <div className="mt-3 flex gap-1 rounded-full border border-[#DFC0B7] bg-white p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setTab("recent")}
              className={`flex-1 rounded-full py-1 font-medium transition-colors ${
                tab === "recent"
                  ? "bg-[#F1EDE7] text-[#1C1C18]"
                  : "text-[#58423B] hover:text-[#1C1C18]"
              }`}
            >
              Recent ({threads.filter((t) => !t.archived).length})
            </button>
            <button
              type="button"
              onClick={() => setTab("archived")}
              className={`flex-1 rounded-full py-1 font-medium transition-colors ${
                tab === "archived"
                  ? "bg-[#F1EDE7] text-[#1C1C18]"
                  : "text-[#58423B] hover:text-[#1C1C18]"
              }`}
            >
              Archived ({threads.filter((t) => t.archived).length})
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          {visible.length === 0 ? (
            <p className="py-10 text-center text-xs text-[#58423B]">
              {tab === "archived"
                ? "No archived chats."
                : "No saved chats yet. Start chatting with Genie!"}
            </p>
          ) : (
            <ul className="space-y-2">
              {visible.map((thread) => {
                const isActive = thread.id === activeThreadId;
                return (
                  <li
                    key={thread.id}
                    className={`rounded-[14px] border p-3 transition-colors ${
                      isActive
                        ? "border-[#972B07]/60 bg-white shadow-xs"
                        : "border-[#DFC0B7]/75 bg-white/80 hover:bg-white"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        selectThread(thread.id);
                        onClose();
                      }}
                      className="w-full text-left"
                    >
                      <p className="truncate text-xs font-semibold text-[#1C1C18]">
                        {thread.title}
                      </p>
                      <p className="mt-0.5 text-[10px] text-[#58423B]">
                        {thread.messages.length} messages ·{" "}
                        {new Date(thread.updatedAt).toLocaleString("en-IN", {
                          month: "short",
                          day: "numeric",
                          hour: "numeric",
                          minute: "2-digit",
                        })}
                      </p>
                    </button>

                    <div className="mt-2 flex items-center justify-end gap-1.5 border-t border-[#DFC0B7]/45 pt-2">
                      <button
                        type="button"
                        onClick={() => toggleArchiveThread(thread.id)}
                        className="inline-flex items-center gap-1 rounded-full border border-[#DFC0B7] px-2.5 py-1 text-[10px] font-medium text-[#58423B] hover:bg-[#F1EDE7] hover:text-[#1C1C18]"
                      >
                        {thread.archived ? (
                          <>
                            <ArchiveRestore className="h-3 w-3" aria-hidden="true" />
                            Unarchive
                          </>
                        ) : (
                          <>
                            <Archive className="h-3 w-3" aria-hidden="true" />
                            Archive
                          </>
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteThreadFrontendOnly(thread.id)}
                        title="Remove from your browser list (backend preferences stay saved)"
                        className="inline-flex items-center gap-1 rounded-full border border-[#DFC0B7] px-2.5 py-1 text-[10px] font-medium text-[#58423B] hover:border-[#BA1A1A]/50 hover:text-[#BA1A1A]"
                      >
                        <Trash2 className="h-3 w-3" aria-hidden="true" />
                        Delete
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
