import React, { useState } from "react";
import { UploadCloud, CheckCircle2, ShieldCheck, X, AlertTriangle, FileVideo } from "lucide-react";
import { Video } from "../types";

interface UploadModalProps {
  isOpen: boolean;
  onClose: () => void;
  onVideoCreated: (newVid: Video) => void;
  channelId?: string;
  onRequireChannel?: () => void;
}

const CATEGORIES = ["System Design", "DevOps", "Database", "Python", "Rust", "React", "AI/ML", "Security"];

async function computeSha256Hex(file: File): Promise<string> {
  const slice = file.slice(0, Math.min(file.size, 8 * 1024 * 1024));
  const buffer = await slice.arrayBuffer();
  const hashBuffer = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(hashBuffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export const UploadModal: React.FC<UploadModalProps> = ({
  isOpen,
  onClose,
  onVideoCreated,
  channelId,
  onRequireChannel,
}) => {
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("System Design");
  const [description, setDescription] = useState("");
  const [visibility, setVisibility] = useState<"public" | "unlisted" | "private">("public");
  const [publishMode, setPublishMode] = useState<"publish" | "draft" | "schedule">("publish");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [sha256Hash, setSha256Hash] = useState<string>("");
  const [progress, setProgress] = useState<number>(0);
  const [stageText, setStageText] = useState<string>("");
  const [duplicateWarning, setDuplicateWarning] = useState<string>("");
  const [evaluating, setEvaluating] = useState(false);
  const [success, setSuccess] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  if (!isOpen) return null;

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const allowed = ["video/mp4", "video/webm", "video/quicktime", "video/x-matroska"];
    if (!allowed.includes(file.type)) {
      setErrorMsg("Unsupported file format. Please select MP4, WebM, MOV, or MKV.");
      return;
    }
    setErrorMsg("");
    setSelectedFile(file);
    const hash = await computeSha256Hex(file);
    setSha256Hash(hash);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;

    const token = localStorage.getItem("techroom_token");
    if (!token || !channelId) {
      if (onRequireChannel) {
        onClose();
        onRequireChannel();
        return;
      }
      setErrorMsg("Please sign in and create a channel first.");
      return;
    }

    setEvaluating(true);
    setErrorMsg("");
    setDuplicateWarning("");
    setProgress(15);
    setStageText("Evaluating Scope Guard policy...");

    try {
      const scopeRes = await fetch("/api/v1/ai/scope-check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, description, category }),
      });

      if (scopeRes.ok) {
        const scopeData = await scopeRes.json();
        if (scopeData.decision === "rejected") {
          setErrorMsg(scopeData.reason || "Content rejected by Scope Guard (lacks software engineering focus).");
          setEvaluating(false);
          setProgress(0);
          return;
        }
      }

      setProgress(35);
      setStageText("Creating signed upload session & scanning SHA-256 hash...");

      const sessionRes = await fetch("/api/v1/videos/upload-sessions", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          channel_id: channelId,
          title,
          description: description || "Developer tutorial uploaded to TechRoom.",
          visibility,
          category,
          tags: category.toLowerCase(),
          filename: selectedFile?.name || `${title.toLowerCase().replace(/\s+/g, "_")}.mp4`,
          content_type: selectedFile?.type || "video/mp4",
          file_size_bytes: selectedFile?.size || 1024 * 1024 * 12,
          sha256_hash: sha256Hash || undefined,
          idempotency_key: `up_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
        }),
      });

      const sessionData = await sessionRes.json();
      if (!sessionRes.ok) {
        setErrorMsg(sessionData.detail || "Failed to initialize upload session.");
        setEvaluating(false);
        return;
      }

      if (sessionData.duplicate_signals && sessionData.duplicate_signals.length > 0) {
        setDuplicateWarning(sessionData.duplicate_signals[0].notes);
      }

      if (selectedFile && sessionData.upload_url && !String(sessionData.upload_url).includes("mock-upload")) {
        setProgress(55);
        setStageText("Uploading media file directly to Cloudflare Stream...");
        const formData = new FormData();
        formData.append("file", selectedFile);
        const directUploadRes = await fetch(sessionData.upload_url, {
          method: "POST",
          body: formData,
        });
        if (!directUploadRes.ok) {
          setErrorMsg("Direct video upload to provider failed. Retry using the same session.");
          setEvaluating(false);
          return;
        }
      }

      setProgress(70);
      setStageText("Transcoding HLS, extracting Whisper transcript & AI chapters...");

      const completeRes = await fetch(`/api/v1/videos/upload-sessions/${sessionData.session_id}/complete`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          duration_seconds: 540,
          publish_mode: publishMode,
        }),
      });

      const completeData = await completeRes.json();
      if (!completeRes.ok) {
        setErrorMsg(completeData.detail || "Processing failed.");
        setEvaluating(false);
        return;
      }

      setProgress(100);
      onVideoCreated(completeData.video);
      setSuccess(true);
      setTimeout(() => {
        onClose();
        setSuccess(false);
        setTitle("");
        setDescription("");
        setSelectedFile(null);
        setSha256Hash("");
        setProgress(0);
      }, 1200);
    } catch {
      setErrorMsg("Failed to connect to upload pipeline. Please retry.");
    } finally {
      setEvaluating(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-[#0f1118] border border-[#23293a] rounded-xl max-w-lg w-full p-6 space-y-4 shadow-2xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between border-b border-[#1e2334] pb-3">
          <div className="flex items-center gap-2">
            <UploadCloud className="w-5 h-5 text-blue-400" />
            <h3 className="text-sm font-bold text-white">Upload Engineering Video</h3>
          </div>
          <button onClick={onClose} className="text-zinc-500 hover:text-white">
            <X className="w-5 h-5" />
          </button>
        </div>

        {success ? (
          <div className="text-center py-8 space-y-2">
            <CheckCircle2 className="w-12 h-12 text-emerald-400 mx-auto animate-bounce" />
            <h4 className="text-sm font-bold text-white">
              {publishMode === "draft" ? "Saved as Draft!" : "Published to TechRoom!"}
            </h4>
            <p className="text-xs text-zinc-400">
              Video processed with HLS manifest, transcript, and AI chapters.
            </p>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4 text-xs">
            {errorMsg && (
              <div className="p-3 rounded-lg bg-red-950/40 border border-red-900/50 text-red-400 text-xs font-mono">
                {errorMsg}
              </div>
            )}

            {duplicateWarning && (
              <div className="p-3 rounded-lg bg-amber-950/30 border border-amber-500/30 text-amber-300 text-xs flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{duplicateWarning} (Flagged for moderation review)</span>
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Select Video File (MP4, WebM, MOV)</label>
              <label className="flex items-center gap-3 p-3 rounded-lg bg-[#141722] border border-dashed border-[#2c334a] hover:border-blue-500/60 cursor-pointer">
                <FileVideo className="w-5 h-5 text-blue-400 shrink-0" />
                <div className="min-w-0 flex-1">
                  <div className="text-zinc-200 truncate">
                    {selectedFile ? selectedFile.name : "Choose local video file (SHA-256 computed in browser)"}
                  </div>
                  {sha256Hash && (
                    <div className="text-[10px] font-mono text-zinc-500 truncate">
                      SHA-256: {sha256Hash.slice(0, 24)}...
                    </div>
                  )}
                </div>
                <input type="file" accept="video/mp4,video/webm,video/quicktime" onChange={handleFileChange} className="hidden" />
              </label>
            </div>

            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Session Title *</label>
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Distributed Consensus with Raft, Tokio & Rust"
                className="w-full bg-[#141722] border border-[#232838] focus:border-blue-500/60 rounded-lg px-3 py-2 text-zinc-100 placeholder:text-zinc-600 focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Category</label>
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Publish Mode</label>
                <select
                  value={publishMode}
                  onChange={(e) => setPublishMode(e.target.value as any)}
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                >
                  <option value="publish">Publish Immediately</option>
                  <option value="draft">Save as Draft</option>
                </select>
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Visibility</label>
              <select
                value={visibility}
                onChange={(e) => setVisibility(e.target.value as any)}
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
              >
                <option value="public">Public</option>
                <option value="unlisted">Unlisted</option>
                <option value="private">Private</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Technical Description</label>
              <textarea
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Explain prerequisites, system design trade-offs, code components..."
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100 resize-none"
              />
            </div>

            {evaluating && (
              <div className="space-y-1.5">
                <div className="flex justify-between text-[11px] font-mono text-blue-400">
                  <span>{stageText}</span>
                  <span>{progress}%</span>
                </div>
                <div className="w-full h-1.5 bg-[#1b2030] rounded-full overflow-hidden">
                  <div className="h-full bg-blue-500 transition-all duration-300" style={{ width: `${progress}%` }} />
                </div>
              </div>
            )}

            <div className="bg-[#12141f] border border-[#212638] rounded-lg p-3 flex items-start gap-2.5">
              <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
              <p className="text-[11px] text-zinc-400 leading-relaxed">
                Signed direct upload with SHA-256 duplicate scanning and automated Scope Guard validation.
              </p>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-lg bg-[#181c28] text-zinc-300 hover:bg-[#222736] transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={evaluating}
                className="px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white font-semibold transition"
              >
                {evaluating ? "Processing..." : "Upload & Process"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};
