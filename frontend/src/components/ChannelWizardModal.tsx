import React, { useState } from "react";
import { X, CheckCircle2, Sparkles, ArrowRight, ArrowLeft } from "lucide-react";
import { ChannelDetail } from "../types";

interface ChannelWizardModalProps {
  isOpen: boolean;
  onClose: () => void;
  onChannelCreated: (channel: ChannelDetail) => void;
}

const CATEGORIES = ["Engineering", "System Design", "DevOps", "Database", "Python", "Rust", "React", "AI/ML", "Security"];

export const ChannelWizardModal: React.FC<ChannelWizardModalProps> = ({
  isOpen,
  onClose,
  onChannelCreated,
}) => {
  const [step, setStep] = useState(1);

  // Step 1: Channel Identity
  const [title, setTitle] = useState("");
  const [handle, setHandle] = useState("");
  const [handleAvailable, setHandleAvailable] = useState<boolean | null>(null);
  const [avatarUrl, setAvatarUrl] = useState("");
  const [bannerUrl, setBannerUrl] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("System Design");

  // Step 2: Creator Info
  const [creatorDisplayName, setCreatorDisplayName] = useState("");
  const [expertiseInput, setExpertiseInput] = useState("Distributed Systems, Backend, Cloud");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [githubUrl, setGithubUrl] = useState("");

  // Step 3: Configuration
  const [defaultVisibility, setDefaultVisibility] = useState<"public" | "unlisted" | "private">("public");
  const [language, setLanguage] = useState("en");
  const [allowComments, setAllowComments] = useState(true);

  // Step 4: Review & Guidelines
  const [guidelinesAccepted, setGuidelinesAccepted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (!isOpen) return null;

  const checkHandle = async (val: string) => {
    const clean = val.toLowerCase().replace(/[^a-z0-9_-]/g, "");
    setHandle(clean);
    if (clean.length < 3) {
      setHandleAvailable(null);
      return;
    }
    try {
      const res = await fetch(`/api/v1/channels/check-handle/${clean}`);
      if (res.ok) {
        const data = await res.json();
        setHandleAvailable(data.available);
      }
    } catch {
      setHandleAvailable(null);
    }
  };

  const handleSubmit = async () => {
    if (!guidelinesAccepted) {
      setError("Please accept the TechRoom Creator Guidelines to continue.");
      return;
    }
    setSubmitting(true);
    setError("");
    const token = localStorage.getItem("techroom_token");
    if (!token) {
      setError("Please sign in first to create a channel.");
      setSubmitting(false);
      return;
    }

    try {
      const res = await fetch("/api/v1/channels", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          handle,
          title,
          description,
          avatar_url: avatarUrl || undefined,
          banner_url: bannerUrl || undefined,
          category,
          creator_display_name: creatorDisplayName || undefined,
          expertise: expertiseInput
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          website_url: websiteUrl || undefined,
          social_links: githubUrl ? { github: githubUrl } : {},
          default_visibility: defaultVisibility,
          language,
          allow_comments: allowComments,
          community_guidelines_accepted: guidelinesAccepted,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Failed to create channel.");
      } else {
        onChannelCreated(data);
        onClose();
      }
    } catch {
      setError("Network error creating channel.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-[#0f1118] border border-[#23293a] rounded-xl max-w-2xl w-full p-6 space-y-5 shadow-2xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between border-b border-[#1e2334] pb-3">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-blue-400" />
              <span>Create Your Engineering Channel</span>
            </h3>
            <p className="text-[11px] text-zinc-400 mt-0.5">Step {step} of 4</p>
          </div>
          <button onClick={onClose} className="text-zinc-500 hover:text-white">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Stepper Bar */}
        <div className="grid grid-cols-4 gap-2">
          {["1. Identity", "2. Creator Info", "3. Config", "4. Review"].map((label, idx) => (
            <div
              key={label}
              className={`px-2.5 py-1.5 rounded text-[11px] font-mono text-center border ${
                step === idx + 1
                  ? "bg-blue-600/20 border-blue-500/50 text-blue-300 font-semibold"
                  : step > idx + 1
                  ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-400"
                  : "bg-[#141722] border-[#1f2433] text-zinc-500"
              }`}
            >
              {label}
            </div>
          ))}
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-950/40 border border-red-900/50 text-red-400 text-xs">
            {error}
          </div>
        )}

        {step === 1 && (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Channel Name *</label>
                <input
                  type="text"
                  required
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Distributed Systems Lab"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Unique Handle (@) *</label>
                <input
                  type="text"
                  required
                  value={handle}
                  onChange={(e) => checkHandle(e.target.value)}
                  placeholder="systems_lab"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100 font-mono"
                />
                {handleAvailable === true && (
                  <p className="text-[10px] text-emerald-400 font-mono">@{handle} is available</p>
                )}
                {handleAvailable === false && (
                  <p className="text-[10px] text-red-400 font-mono">@{handle} is already taken</p>
                )}
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Channel Category</label>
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
              <label className="text-zinc-300 font-medium">Channel Description</label>
              <textarea
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Deep technical tutorials on production architecture, benchmarks, and debugging..."
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100 resize-none"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Logo URL (optional)</label>
                <input
                  type="url"
                  value={avatarUrl}
                  onChange={(e) => setAvatarUrl(e.target.value)}
                  placeholder="https://..."
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Banner URL (optional)</label>
                <input
                  type="url"
                  value={bannerUrl}
                  onChange={(e) => setBannerUrl(e.target.value)}
                  placeholder="https://..."
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                />
              </div>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-4 text-xs">
            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Creator Display Name</label>
              <input
                type="text"
                value={creatorDisplayName}
                onChange={(e) => setCreatorDisplayName(e.target.value)}
                placeholder="Your engineering name"
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Technical Expertise (comma separated)</label>
              <input
                type="text"
                value={expertiseInput}
                onChange={(e) => setExpertiseInput(e.target.value)}
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Website / Portfolio (optional)</label>
                <input
                  type="url"
                  value={websiteUrl}
                  onChange={(e) => setWebsiteUrl(e.target.value)}
                  placeholder="https://yourportfolio.dev"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">GitHub Profile (optional)</label>
                <input
                  type="url"
                  value={githubUrl}
                  onChange={(e) => setGithubUrl(e.target.value)}
                  placeholder="https://github.com/username"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                />
              </div>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Default Video Visibility</label>
                <select
                  value={defaultVisibility}
                  onChange={(e) => setDefaultVisibility(e.target.value as any)}
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                >
                  <option value="public">Public</option>
                  <option value="unlisted">Unlisted</option>
                  <option value="private">Private</option>
                </select>
              </div>
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Primary Language</label>
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                >
                  <option value="en">English</option>
                  <option value="hi">Hindi / Hinglish</option>
                  <option value="es">Spanish</option>
                </select>
              </div>
            </div>
            <label className="flex items-center gap-2.5 p-3 rounded-lg bg-[#141722] border border-[#232838] cursor-pointer">
              <input
                type="checkbox"
                checked={allowComments}
                onChange={(e) => setAllowComments(e.target.checked)}
                className="rounded border-zinc-600"
              />
              <span className="text-zinc-200">Enable timestamped technical comments on uploads</span>
            </label>
          </div>
        )}

        {step === 4 && (
          <div className="space-y-4 text-xs">
            <div className="p-4 rounded-xl bg-[#131622] border border-[#22283a] space-y-2">
              <div className="flex items-center justify-between">
                <h4 className="text-sm font-bold text-white">{title || "Untitled Channel"}</h4>
                <span className="text-[11px] font-mono text-blue-400">@{handle || "handle"}</span>
              </div>
              <p className="text-zinc-400">{description || "No description provided."}</p>
              <div className="flex flex-wrap gap-2 pt-1 text-[10px] font-mono text-zinc-400">
                <span className="px-2 py-0.5 rounded bg-[#1b2030]">{category}</span>
                <span className="px-2 py-0.5 rounded bg-[#1b2030]">Visibility: {defaultVisibility}</span>
                <span className="px-2 py-0.5 rounded bg-[#1b2030]">Lang: {language}</span>
              </div>
            </div>

            <label className="flex items-start gap-2.5 p-3.5 rounded-lg bg-emerald-950/20 border border-emerald-500/30 cursor-pointer">
              <input
                type="checkbox"
                checked={guidelinesAccepted}
                onChange={(e) => setGuidelinesAccepted(e.target.checked)}
                className="mt-0.5"
              />
              <span className="text-zinc-300 leading-relaxed">
                I accept the <strong>TechRoom Creator Guidelines</strong>: all uploads will be original engineering, architecture, or software development content. Duplicate or non-technical content will be flagged.
              </span>
            </label>
          </div>
        )}

        <div className="flex items-center justify-between pt-3 border-t border-[#1e2334]">
          <button
            type="button"
            disabled={step === 1}
            onClick={() => setStep((s) => Math.max(1, s - 1))}
            className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#181c28] disabled:opacity-40 text-zinc-300 text-xs"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Back</span>
          </button>

          {step < 4 ? (
            <button
              type="button"
              onClick={() => {
                if (step === 1 && (!title.trim() || handle.length < 3 || handleAvailable === false)) {
                  setError("Provide a valid channel name and an available handle (min 3 chars).");
                  return;
                }
                setError("");
                setStep((s) => s + 1);
              }}
              className="flex items-center gap-1.5 px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold"
            >
              <span>Next</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          ) : (
            <button
              type="button"
              disabled={submitting}
              onClick={handleSubmit}
              className="flex items-center gap-1.5 px-5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>{submitting ? "Creating..." : "Create Channel & Open Studio"}</span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
