import React, { useEffect, useState } from "react";
import { Settings, ShieldCheck, User as UserIcon, CheckCircle2, Sparkles, Upload } from "lucide-react";
import { UserSession } from "../types";

interface SettingsViewProps {
  userSession: UserSession | null;
  onProfileUpdated: () => void;
  onOpenAuth: (mode: "login" | "register" | "verify") => void;
  onOpenChannelWizard: () => void;
}

export const SettingsView: React.FC<SettingsViewProps> = ({
  userSession,
  onProfileUpdated,
  onOpenAuth,
  onOpenChannelWizard,
}) => {
  const [displayName, setDisplayName] = useState("");
  const [bio, setBio] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [expertise, setExpertise] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    if (userSession) {
      setDisplayName(userSession.display_name || userSession.username);
      setBio(userSession.bio || "");
      setWebsiteUrl(userSession.website_url || "");
      setExpertise((userSession.expertise || []).join(", "));
    }
  }, [userSession]);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    const token = localStorage.getItem("techroom_token");
    if (!token) return;
    setSaving(true);
    setSavedMsg("");
    setErrorMsg("");
    try {
      const res = await fetch("/api/v1/auth/profile", {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          display_name: displayName,
          bio,
          website_url: websiteUrl || null,
          expertise: expertise
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
        }),
      });
      if (res.ok) {
        setSavedMsg("Profile updated successfully.");
        onProfileUpdated();
      } else {
        setErrorMsg("Failed to update profile.");
      }
    } finally {
      setSaving(false);
    }
  };

  const handleAvatarUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    const token = localStorage.getItem("techroom_token");
    if (!file || !token) return;
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch("/api/v1/auth/profile/avatar", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      body: formData,
    });
    if (res.ok) {
      setSavedMsg("Profile picture updated.");
      onProfileUpdated();
    } else {
      setErrorMsg("Failed to upload avatar (PNG/JPEG/WebP, max 5MB).");
    }
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 space-y-7 max-w-4xl mx-auto">
      <div className="space-y-1 pb-3 border-b border-[#1c2130]">
        <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-white flex items-center gap-2">
          <Settings className="w-6 h-6 text-zinc-400" />
          <span>Account & Profile Settings</span>
        </h1>
        <p className="text-xs text-zinc-400">
          Manage your TechRoom identity, email verification, creator channel, and platform preferences.
        </p>
      </div>

      {!userSession ? (
        <div className="p-6 rounded-xl bg-[#10121a] border border-[#1e2332] text-center space-y-3">
          <p className="text-xs text-zinc-300">Sign in to manage your profile, avatar, and channel settings.</p>
          <button
            onClick={() => onOpenAuth("login")}
            className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold"
          >
            Sign In / Register
          </button>
        </div>
      ) : (
        <div className="space-y-6">
          {/* Profile Card */}
          <form onSubmit={handleSaveProfile} className="p-5 rounded-xl bg-[#10121a] border border-[#1e2332] space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-white uppercase tracking-wider font-mono">
                <UserIcon className="w-4 h-4 text-blue-400" />
                <span>User Profile (@{userSession.username})</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="px-2 py-0.5 rounded bg-blue-500/10 text-blue-400 border border-blue-500/20 font-mono uppercase text-[10px]">
                  Role: {userSession.role}
                </span>
                {userSession.email_verified ? (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 font-mono text-[10px]">
                    <CheckCircle2 className="w-3 h-3" /> Verified
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => onOpenAuth("verify")}
                    className="px-2 py-0.5 rounded bg-amber-500/10 text-amber-400 border border-amber-500/20 font-mono text-[10px] hover:bg-amber-500/20"
                  >
                    Verify Email
                  </button>
                )}
              </div>
            </div>

            {savedMsg && <div className="p-2.5 rounded bg-emerald-950/40 border border-emerald-700/40 text-emerald-300">{savedMsg}</div>}
            {errorMsg && <div className="p-2.5 rounded bg-red-950/40 border border-red-700/40 text-red-300">{errorMsg}</div>}

            <div className="flex items-center gap-4">
              <div className="w-14 h-14 rounded-xl bg-[#161a26] border border-[#252b3d] overflow-hidden flex items-center justify-center font-bold text-blue-400 text-base">
                {userSession.avatar_url ? (
                  <img src={userSession.avatar_url} alt={userSession.username} className="w-full h-full object-cover" />
                ) : (
                  userSession.username.slice(0, 2).toUpperCase()
                )}
              </div>
              <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#181c28] hover:bg-[#222738] border border-[#2a3147] text-zinc-200 cursor-pointer">
                <Upload className="w-3.5 h-3.5" />
                <span>Upload Profile Picture</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleAvatarUpload} className="hidden" />
              </label>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Display Name</label>
                <input
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-zinc-300 font-medium">Website / Portfolio</label>
                <input
                  type="url"
                  value={websiteUrl}
                  onChange={(e) => setWebsiteUrl(e.target.value)}
                  placeholder="https://..."
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Technical Expertise</label>
              <input
                type="text"
                value={expertise}
                onChange={(e) => setExpertise(e.target.value)}
                placeholder="Python, Distributed Systems, Kubernetes"
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Bio</label>
              <textarea
                rows={3}
                value={bio}
                onChange={(e) => setBio(e.target.value)}
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100 resize-none"
              />
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold"
              >
                {saving ? "Saving..." : "Save Profile"}
              </button>
            </div>
          </form>

          {/* Channel Onboarding Card */}
          {!userSession.has_channel && (
            <div className="p-5 rounded-xl bg-gradient-to-r from-[#121626] to-[#10121a] border border-blue-500/30 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
              <div className="space-y-1">
                <h3 className="text-sm font-bold text-white flex items-center gap-1.5">
                  <Sparkles className="w-4 h-4 text-blue-400" />
                  <span>Create Your Engineering Channel</span>
                </h3>
                <p className="text-xs text-zinc-400">
                  Start publishing engineering videos and tutorials while preserving all your viewer capabilities.
                </p>
              </div>
              <button
                onClick={onOpenChannelWizard}
                className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold shrink-0"
              >
                Create Your Channel
              </button>
            </div>
          )}

          {/* Scope Guard */}
          <div className="p-5 rounded-xl bg-[#10121a] border border-[#1e2332] space-y-2">
            <div className="flex items-center gap-2 text-xs font-bold text-white uppercase tracking-wider font-mono">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <span>Scope Guard & Duplicate Protection</span>
            </div>
            <p className="text-xs text-zinc-400">
              All uploaded videos undergo automated developer-only Scope Guard checks and SHA-256 / perceptual fingerprint duplicate scanning.
            </p>
          </div>
        </div>
      )}
    </div>
  );
};
