import React, { useEffect, useState } from "react";
import {
  Video as VideoIcon,
  Plus,
  ShieldCheck,
  Trash2,
  ExternalLink,
  Clock,
  Eye,
  Users,
  AlertTriangle,
  Sparkles,
} from "lucide-react";
import { Video } from "../types";

interface CreatorViewProps {
  onOpenUploadModal: () => void;
  onOpenVideo: (video: Video) => void;
  onOpenChannelWizard: () => void;
  onOpenPublicChannel: (handle: string) => void;
  onRequireAuth: () => void;
  refreshTrigger?: number;
}

export const CreatorView: React.FC<CreatorViewProps> = ({
  onOpenUploadModal,
  onOpenVideo,
  onOpenChannelWizard,
  onOpenPublicChannel,
  onRequireAuth,
  refreshTrigger = 0,
}) => {
  const [loading, setLoading] = useState(true);
  const [hasChannel, setHasChannel] = useState(false);
  const [activeChannel, setActiveChannel] = useState<any>(null);
  const [analytics, setAnalytics] = useState({
    total_views: 0,
    watch_time_seconds: 0,
    subscribers: 0,
    published_count: 0,
    draft_count: 0,
    processing_count: 0,
  });
  const [videos, setVideos] = useState<Video[]>([]);
  const [statusFilter, setStatusFilter] = useState<"all" | "ready" | "draft" | "processing">("all");
  const token = localStorage.getItem("techroom_token");

  const loadStudio = async () => {
    if (!token) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await fetch("/api/v1/videos/studio/my-videos", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setHasChannel(data.has_channel);
        setActiveChannel(data.active_channel);
        setAnalytics(data.analytics);
        setVideos(data.videos || []);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadStudio();
  }, [token, refreshTrigger]);

  const handlePublishDraft = async (vid: Video) => {
    if (!token) return;
    const res = await fetch(`/api/v1/videos/${vid.id}`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ status: "ready", visibility: "public" }),
    });
    if (res.ok) loadStudio();
  };

  const handleDeleteVideo = async (vid: Video) => {
    if (!token) return;
    const res = await fetch(`/api/v1/videos/${vid.id}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${token}` },
    });
    if (res.ok) loadStudio();
  };

  if (!token) {
    return (
      <div className="p-8 max-w-3xl mx-auto text-center space-y-4">
        <VideoIcon className="w-12 h-12 text-blue-400 mx-auto" />
        <h2 className="text-xl font-bold text-white">Creator Studio</h2>
        <p className="text-xs text-zinc-400">
          Sign in to your TechRoom account to create your engineering channel, upload original tutorials, and monitor real analytics.
        </p>
        <button
          onClick={onRequireAuth}
          className="px-5 py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold"
        >
          Sign In to Continue
        </button>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="p-8 max-w-7xl mx-auto text-xs font-mono text-zinc-400">
        Loading Creator Studio...
      </div>
    );
  }

  if (!hasChannel) {
    return (
      <div className="p-8 max-w-3xl mx-auto text-center space-y-5 mt-8 rounded-2xl bg-[#10121a] border border-[#1e2332]">
        <div className="w-14 h-14 rounded-2xl bg-blue-600/15 border border-blue-500/30 flex items-center justify-center mx-auto">
          <Sparkles className="w-7 h-7 text-blue-400" />
        </div>
        <div className="space-y-2">
          <h2 className="text-xl font-bold text-white">Launch Your Engineering Channel</h2>
          <p className="text-xs text-zinc-400 max-w-lg mx-auto leading-relaxed">
            Your account currently has <span className="text-blue-400 font-mono">VIEWER</span> privileges. Complete the 4-step channel wizard to unlock Creator Studio, upload tutorials, and build your audience while keeping all viewer capabilities.
          </p>
        </div>
        <button
          onClick={onOpenChannelWizard}
          className="inline-flex items-center gap-2 px-6 py-3 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold shadow-lg shadow-blue-600/20 transition"
        >
          <Plus className="w-4 h-4" />
          <span>Create Your Channel</span>
        </button>
      </div>
    );
  }

  const filteredVideos = videos.filter((v) => {
    if (statusFilter === "all") return true;
    if (statusFilter === "processing") return ["uploading", "processing", "scheduled"].includes(v.status);
    return v.status === statusFilter;
  });

  const formatDuration = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = Math.floor(secs % 60);
    return `${m}:${s < 10 ? "0" : ""}${s}`;
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 space-y-7 max-w-7xl mx-auto">
      {/* Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 pb-3 border-b border-[#1c2130]">
        <div>
          <div className="flex items-center gap-2.5">
            <VideoIcon className="w-6 h-6 text-blue-400" />
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-white">
              {activeChannel?.title || "Creator Studio"}
            </h1>
            {activeChannel?.handle && (
              <button
                onClick={() => onOpenPublicChannel(activeChannel.handle)}
                className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded bg-[#161a26] hover:bg-[#1e2333] border border-[#252b3d] text-[11px] font-mono text-blue-400"
              >
                <span>@{activeChannel.handle}</span>
                <ExternalLink className="w-3 h-3" />
              </button>
            )}
          </div>
          <p className="text-xs text-zinc-400 mt-1">
            Real-time channel telemetry, upload pipeline, drafts, and duplicate moderation signals.
          </p>
        </div>

        <button
          onClick={onOpenUploadModal}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold shadow-sm transition"
        >
          <Plus className="w-4 h-4" />
          <span>Upload Video</span>
        </button>
      </div>

      {/* Real Analytics Overview Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="p-4 rounded-xl bg-[#10121a] border border-[#1d2230] space-y-1">
          <span className="text-xs text-zinc-500 flex items-center gap-1.5">
            <Eye className="w-3.5 h-3.5 text-blue-400" /> Total Views
          </span>
          <div className="text-xl font-bold text-white font-mono">
            {analytics.total_views.toLocaleString()}
          </div>
          <span className="text-[10px] text-zinc-500">Tracked from real plays</span>
        </div>

        <div className="p-4 rounded-xl bg-[#10121a] border border-[#1d2230] space-y-1">
          <span className="text-xs text-zinc-500 flex items-center gap-1.5">
            <Clock className="w-3.5 h-3.5 text-indigo-400" /> Watch Time
          </span>
          <div className="text-xl font-bold text-white font-mono">
            {Math.round(analytics.watch_time_seconds / 60)} mins
          </div>
          <span className="text-[10px] text-zinc-500">Aggregated watch events</span>
        </div>

        <div className="p-4 rounded-xl bg-[#10121a] border border-[#1d2230] space-y-1">
          <span className="text-xs text-zinc-500 flex items-center gap-1.5">
            <Users className="w-3.5 h-3.5 text-emerald-400" /> Subscribers
          </span>
          <div className="text-xl font-bold text-white font-mono">
            {analytics.subscribers.toLocaleString()}
          </div>
          <span className="text-[10px] text-zinc-500">Unique verified subscribers</span>
        </div>

        <div className="p-4 rounded-xl bg-[#10121a] border border-[#1d2230] space-y-1">
          <span className="text-xs text-zinc-500 flex items-center gap-1.5">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" /> Published / Drafts
          </span>
          <div className="text-xl font-bold text-white font-mono">
            {analytics.published_count} / {analytics.draft_count}
          </div>
          <span className="text-[10px] text-zinc-500">
            {analytics.processing_count} processing
          </span>
        </div>
      </div>

      {/* Filter Tabs */}
      <div className="flex items-center gap-2">
        {[
          { id: "all", label: `All (${videos.length})` },
          { id: "ready", label: `Published (${analytics.published_count})` },
          { id: "draft", label: `Drafts (${analytics.draft_count})` },
          { id: "processing", label: `Processing / Scheduled (${analytics.processing_count})` },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setStatusFilter(t.id as any)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
              statusFilter === t.id
                ? "bg-blue-600 text-white"
                : "bg-[#121520] text-zinc-400 hover:text-zinc-200 border border-[#202637]"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Video Content Table */}
      <div className="p-5 rounded-xl bg-[#10121a] border border-[#1e2332] space-y-4">
        {filteredVideos.length === 0 ? (
          <div className="py-10 text-center space-y-2">
            <p className="text-sm font-semibold text-zinc-300">No videos in this view yet</p>
            <p className="text-xs text-zinc-500">
              Click "Upload Video" to start an upload session with SHA-256 duplicate scanning and AI chaptering.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#1c2130] text-[10px] font-mono text-zinc-500 uppercase">
                <tr>
                  <th className="pb-3 font-semibold">Video</th>
                  <th className="pb-3 font-semibold">Visibility</th>
                  <th className="pb-3 font-semibold">Status</th>
                  <th className="pb-3 font-semibold">Views</th>
                  <th className="pb-3 font-semibold">Duration</th>
                  <th className="pb-3 font-semibold text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#181c28]">
                {filteredVideos.map((vid) => (
                  <tr key={vid.id} className="hover:bg-[#141824] transition">
                    <td className="py-3 pr-4">
                      <div
                        onClick={() => vid.status === "ready" && onOpenVideo(vid)}
                        className="flex items-center gap-3 cursor-pointer"
                      >
                        <div className="w-16 h-9 rounded bg-zinc-900 overflow-hidden shrink-0">
                          {vid.thumbnail_url && (
                            <img src={vid.thumbnail_url} alt={vid.title} className="w-full h-full object-cover" />
                          )}
                        </div>
                        <div>
                          <div className="font-semibold text-zinc-100 hover:text-blue-400 line-clamp-1">
                            {vid.title}
                          </div>
                          {vid.duplicate_flag && (
                            <span className="inline-flex items-center gap-1 text-[10px] text-amber-400 font-mono mt-0.5">
                              <AlertTriangle className="w-3 h-3" /> Duplicate signal flagged for review
                            </span>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="py-3 font-mono text-zinc-400 capitalize">{vid.visibility}</td>
                    <td className="py-3">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-mono uppercase ${
                          vid.status === "ready"
                            ? "bg-emerald-500/10 text-emerald-400 border border-emerald-500/20"
                            : vid.status === "draft"
                            ? "bg-zinc-500/10 text-zinc-300 border border-zinc-500/20"
                            : "bg-amber-500/10 text-amber-400 border border-amber-500/20"
                        }`}
                      >
                        {vid.status}
                      </span>
                    </td>
                    <td className="py-3 font-mono text-zinc-300">{vid.views_count.toLocaleString()}</td>
                    <td className="py-3 font-mono text-zinc-400">{formatDuration(vid.duration_seconds)}</td>
                    <td className="py-3 text-right space-x-2">
                      {vid.status === "draft" && (
                        <button
                          onClick={() => handlePublishDraft(vid)}
                          className="px-2.5 py-1 rounded bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-400 text-[11px] font-medium"
                        >
                          Publish
                        </button>
                      )}
                      <button
                        onClick={() => handleDeleteVideo(vid)}
                        className="p-1.5 rounded hover:bg-red-950/50 text-zinc-500 hover:text-red-400 transition"
                        title="Soft-delete video"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
