import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Globe,
  Play,
  ShieldCheck,
  Users,
  Video as VideoIcon,
  ListVideo,
  Flame,
} from "lucide-react";
import { ChannelDetail, Video } from "../types";

interface ChannelViewProps {
  handle: string;
  onOpenVideo: (video: Video) => void;
  onRequireAuth: () => void;
}

export const ChannelView: React.FC<ChannelViewProps> = ({
  handle,
  onOpenVideo,
  onRequireAuth,
}) => {
  const [channel, setChannel] = useState<ChannelDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"videos" | "popular" | "playlists" | "about">("videos");
  const [subscribing, setSubscribing] = useState(false);

  const loadChannel = async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem("techroom_token");
      const res = await fetch(`/api/v1/channels/${handle}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (res.ok) {
        setChannel(await res.json());
      } else {
        setChannel(null);
      }
    } catch {
      setChannel(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadChannel();
  }, [handle]);

  const handleToggleSubscribe = async () => {
    if (!channel) return;
    const token = localStorage.getItem("techroom_token");
    if (!token) {
      onRequireAuth();
      return;
    }
    setSubscribing(true);
    try {
      const res = await fetch(`/api/v1/channels/${channel.id}/subscribe`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setChannel((prev) =>
          prev
            ? {
                ...prev,
                is_subscribed: data.subscribed,
                subscribers_count: data.subscribers_count,
              }
            : null
        );
      }
    } finally {
      setSubscribing(false);
    }
  };

  if (loading) {
    return (
      <div className="p-8 max-w-6xl mx-auto text-xs text-zinc-400 font-mono">
        Loading channel @{handle}...
      </div>
    );
  }

  if (!channel) {
    return (
      <div className="p-8 max-w-4xl mx-auto text-center space-y-3">
        <h2 className="text-lg font-bold text-white">Channel Not Found</h2>
        <p className="text-xs text-zinc-400">
          No engineering channel exists with handle <code className="text-blue-400">@{handle}</code>.
        </p>
      </div>
    );
  }

  const displayedVideos = tab === "popular" ? channel.popular_videos || [] : channel.videos || [];

  return (
    <div className="max-w-7xl mx-auto pb-12">
      {/* Banner */}
      <div className="h-44 sm:h-56 bg-gradient-to-r from-[#11172a] via-[#171d36] to-[#0f1320] relative overflow-hidden border-b border-[#1e2332]">
        {channel.banner_url && (
          <img src={channel.banner_url} alt={channel.title} className="w-full h-full object-cover opacity-80" />
        )}
      </div>

      {/* Channel Header */}
      <div className="px-4 sm:px-8 -mt-10 relative z-10 flex flex-col sm:flex-row items-start sm:items-end justify-between gap-4 pb-6 border-b border-[#1c2130]">
        <div className="flex items-end gap-4">
          <div className="w-20 h-20 sm:w-24 sm:h-24 rounded-2xl bg-[#151926] border-4 border-[#0a0c12] overflow-hidden flex items-center justify-center text-2xl font-bold text-blue-400 shadow-xl">
            {channel.avatar_url ? (
              <img src={channel.avatar_url} alt={channel.title} className="w-full h-full object-cover" />
            ) : (
              channel.title.slice(0, 2).toUpperCase()
            )}
          </div>
          <div className="space-y-1 pb-1">
            <div className="flex items-center gap-2">
              <h1 className="text-xl sm:text-2xl font-bold text-white">{channel.title}</h1>
              {channel.is_verified && (
                <CheckCircle2 className="w-4 h-4 text-blue-400" />
              )}
            </div>
            <div className="flex flex-wrap items-center gap-3 text-xs text-zinc-400 font-mono">
              <span className="text-blue-400">@{channel.handle}</span>
              <span>•</span>
              <span className="flex items-center gap-1">
                <Users className="w-3.5 h-3.5" />
                {channel.subscribers_count.toLocaleString()} subscribers
              </span>
              <span>•</span>
              <span className="flex items-center gap-1">
                <VideoIcon className="w-3.5 h-3.5" />
                {channel.published_videos_count} videos
              </span>
            </div>
          </div>
        </div>

        <button
          onClick={handleToggleSubscribe}
          disabled={subscribing}
          className={`px-5 py-2.5 rounded-lg text-xs font-semibold transition shadow-sm ${
            channel.is_subscribed
              ? "bg-[#1a1f2e] text-zinc-200 border border-[#2a3148] hover:bg-[#23293d]"
              : "bg-blue-600 hover:bg-blue-500 text-white"
          }`}
        >
          {channel.is_subscribed ? "Subscribed" : "Subscribe"}
        </button>
      </div>

      {/* Navigation Tabs */}
      <div className="px-4 sm:px-8 flex items-center gap-6 border-b border-[#1c2130] text-xs font-medium">
        {[
          { id: "videos", label: "Videos", icon: VideoIcon },
          { id: "popular", label: "Popular Uploads", icon: Flame },
          { id: "playlists", label: "Playlists", icon: ListVideo },
          { id: "about", label: "About", icon: ShieldCheck },
        ].map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              onClick={() => setTab(t.id as any)}
              className={`flex items-center gap-1.5 py-3 border-b-2 transition ${
                active
                  ? "border-blue-500 text-white font-semibold"
                  : "border-transparent text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{t.label}</span>
            </button>
          );
        })}
      </div>

      {/* Tab Content */}
      <div className="p-4 sm:p-8">
        {(tab === "videos" || tab === "popular") && (
          displayedVideos.length === 0 ? (
            <div className="p-10 rounded-xl bg-[#10121a] border border-[#1e2332] text-center space-y-2">
              <VideoIcon className="w-8 h-8 text-zinc-600 mx-auto" />
              <p className="text-sm font-semibold text-zinc-200">No published videos yet</p>
              <p className="text-xs text-zinc-500">This channel has not published any engineering sessions yet.</p>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
              {displayedVideos.map((vid) => (
                <div
                  key={vid.id}
                  onClick={() => onOpenVideo(vid)}
                  className="rounded-xl bg-[#10121a] border border-[#1e2332] hover:border-blue-500/40 overflow-hidden cursor-pointer group transition"
                >
                  <div className="relative aspect-video bg-zinc-950">
                    {vid.thumbnail_url ? (
                      <img src={vid.thumbnail_url} alt={vid.title} className="w-full h-full object-cover" />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-zinc-600">
                        <Play className="w-8 h-8" />
                      </div>
                    )}
                    <span className="absolute bottom-2 right-2 px-1.5 py-0.5 rounded bg-black/80 text-[10px] font-mono text-white">
                      {Math.floor(vid.duration_seconds / 60)}:{String(vid.duration_seconds % 60).padStart(2, "0")}
                    </span>
                  </div>
                  <div className="p-4 space-y-1.5">
                    <h4 className="text-xs font-semibold text-zinc-100 group-hover:text-blue-400 line-clamp-2">
                      {vid.title}
                    </h4>
                    <div className="flex items-center justify-between text-[11px] font-mono text-zinc-500">
                      <span>{vid.category}</span>
                      <span>{vid.views_count.toLocaleString()} views</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )
        )}

        {tab === "playlists" && (
          (channel.playlists || []).length === 0 ? (
            <div className="p-10 rounded-xl bg-[#10121a] border border-[#1e2332] text-center text-xs text-zinc-400">
              No public playlists created on this channel yet.
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {channel.playlists?.map((p) => (
                <div key={p.id} className="p-4 rounded-xl bg-[#10121a] border border-[#1e2332] space-y-1">
                  <h4 className="text-sm font-bold text-white">{p.title}</h4>
                  <p className="text-xs text-zinc-400">{p.description || "Curated engineering series."}</p>
                </div>
              ))}
            </div>
          )
        )}

        {tab === "about" && (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <div className="md:col-span-2 p-5 rounded-xl bg-[#10121a] border border-[#1e2332] space-y-4">
              <h3 className="text-sm font-bold text-white">About {channel.title}</h3>
              <p className="text-xs text-zinc-300 leading-relaxed">
                {channel.description || "No description provided."}
              </p>
              {channel.expertise && channel.expertise.length > 0 && (
                <div className="space-y-1.5 pt-2">
                  <span className="text-[11px] font-mono text-zinc-500 uppercase">Technical Expertise</span>
                  <div className="flex flex-wrap gap-2">
                    {channel.expertise.map((exp) => (
                      <span key={exp} className="px-2.5 py-1 rounded bg-[#161a26] border border-[#242a3d] text-xs text-blue-300">
                        {exp}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="p-5 rounded-xl bg-[#10121a] border border-[#1e2332] space-y-3 text-xs">
              <h3 className="text-sm font-bold text-white">Creator Details</h3>
              <div className="text-zinc-400">
                <span className="text-zinc-500">Creator:</span>{" "}
                <span className="text-zinc-200">{channel.creator_display_name || channel.handle}</span>
              </div>
              <div className="text-zinc-400">
                <span className="text-zinc-500">Category:</span>{" "}
                <span className="text-zinc-200">{channel.category}</span>
              </div>
              {channel.website_url && (
                <a
                  href={channel.website_url}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center gap-1.5 text-blue-400 hover:underline"
                >
                  <Globe className="w-3.5 h-3.5" />
                  <span>{channel.website_url}</span>
                </a>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
