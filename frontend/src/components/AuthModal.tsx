import React, { useState } from "react";
import { X, Mail, Lock, User, CheckCircle2, KeyRound, ShieldCheck } from "lucide-react";

interface AuthModalProps {
  isOpen: boolean;
  initialMode?: "login" | "register" | "verify";
  onClose: () => void;
  onAuthenticated: (token: string) => void;
}

export const AuthModal: React.FC<AuthModalProps> = ({
  isOpen,
  initialMode = "login",
  onClose,
  onAuthenticated,
}) => {
  const [mode, setMode] = useState<"login" | "register" | "verify" | "forgot" | "reset">(initialMode);
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [tokenInput, setTokenInput] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  if (!isOpen) return null;

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Invalid credentials");
      } else {
        localStorage.setItem("techroom_token", data.access_token);
        localStorage.setItem("techroom_refresh", data.refresh_token);
        onAuthenticated(data.access_token);
        onClose();
      }
    } catch {
      setError("Network error connecting to authentication server.");
    } finally {
      setLoading(false);
    }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/v1/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, username, password, role: "viewer" }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Registration failed");
      } else {
        // Automatically sign in to get token
        const loginRes = await fetch("/api/v1/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email, password }),
        });
        if (loginRes.ok) {
          const tokens = await loginRes.json();
          localStorage.setItem("techroom_token", tokens.access_token);
          localStorage.setItem("techroom_refresh", tokens.refresh_token);
          onAuthenticated(tokens.access_token);
        }
        if (data.verification_token) {
          setTokenInput(data.verification_token);
        }
        setInfo("Account created with VIEWER role. Please verify your email below.");
        setMode("verify");
      }
    } catch {
      setError("Network error during registration.");
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/v1/auth/verify-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: tokenInput }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Verification failed");
      } else {
        const token = localStorage.getItem("techroom_token");
        if (token) onAuthenticated(token);
        onClose();
      }
    } catch {
      setError("Verification request failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleForgot = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/v1/auth/forgot-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });
      const data = await res.json();
      if (data.reset_token) setTokenInput(data.reset_token);
      setInfo("If that email exists, a password reset token has been generated.");
      setMode("reset");
    } catch {
      setError("Failed to request password reset.");
    } finally {
      setLoading(false);
    }
  };

  const handleReset = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/v1/auth/reset-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: tokenInput, new_password: newPassword }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Reset failed");
      } else {
        setInfo("Password updated. You can now sign in.");
        setMode("login");
      }
    } catch {
      setError("Failed to reset password.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-[#0f1118] border border-[#23293a] rounded-xl max-w-md w-full p-6 space-y-5 shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#1e2334] pb-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-blue-400" />
            <h3 className="text-sm font-bold text-white">
              {mode === "login" && "Sign In to TechRoom"}
              {mode === "register" && "Create TechRoom Account"}
              {mode === "verify" && "Verify Your Email"}
              {mode === "forgot" && "Reset Password"}
              {mode === "reset" && "Set New Password"}
            </h3>
          </div>
          <button onClick={onClose} className="text-zinc-500 hover:text-white">
            <X className="w-5 h-5" />
          </button>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-950/40 border border-red-900/50 text-red-400 text-xs">
            {error}
          </div>
        )}
        {info && (
          <div className="p-3 rounded-lg bg-emerald-950/40 border border-emerald-900/50 text-emerald-400 text-xs">
            {info}
          </div>
        )}

        {mode === "login" && (
          <form onSubmit={handleLogin} className="space-y-4 text-xs">
            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Email</label>
              <div className="relative">
                <Mail className="w-4 h-4 text-zinc-500 absolute left-3 top-2.5" />
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.dev"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg pl-9 pr-3 py-2 text-zinc-100 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Password</label>
              <div className="relative">
                <Lock className="w-4 h-4 text-zinc-500 absolute left-3 top-2.5" />
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg pl-9 pr-3 py-2 text-zinc-100 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold transition"
            >
              {loading ? "Signing in..." : "Sign In"}
            </button>
            <div className="flex items-center justify-between pt-2 text-zinc-400">
              <button type="button" onClick={() => setMode("register")} className="hover:text-blue-400">
                Create new account
              </button>
              <button type="button" onClick={() => setMode("forgot")} className="hover:text-blue-400">
                Forgot password?
              </button>
            </div>
          </form>
        )}

        {mode === "register" && (
          <form onSubmit={handleRegister} className="space-y-4 text-xs">
            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Username</label>
              <div className="relative">
                <User className="w-4 h-4 text-zinc-500 absolute left-3 top-2.5" />
                <input
                  type="text"
                  required
                  minLength={3}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="tanish_dev"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg pl-9 pr-3 py-2 text-zinc-100 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Email</label>
              <div className="relative">
                <Mail className="w-4 h-4 text-zinc-500 absolute left-3 top-2.5" />
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.dev"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg pl-9 pr-3 py-2 text-zinc-100 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <label className="text-zinc-300 font-medium">Password (min 8 chars)</label>
              <div className="relative">
                <Lock className="w-4 h-4 text-zinc-500 absolute left-3 top-2.5" />
                <input
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="StrongPassword123!"
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg pl-9 pr-3 py-2 text-zinc-100 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>
            <p className="text-[11px] text-zinc-500">
              All new accounts start as <span className="text-blue-400 font-mono">VIEWER</span>. You can create a Creator Channel anytime.
            </p>
            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold transition"
            >
              {loading ? "Creating account..." : "Sign Up as Viewer"}
            </button>
            <div className="text-center pt-1 text-zinc-400">
              <button type="button" onClick={() => setMode("login")} className="hover:text-blue-400">
                Already have an account? Sign In
              </button>
            </div>
          </form>
        )}

        {mode === "verify" && (
          <form onSubmit={handleVerifyEmail} className="space-y-4 text-xs">
            <p className="text-zinc-400">
              Enter your email verification token to activate full account privileges.
            </p>
            <div className="relative">
              <CheckCircle2 className="w-4 h-4 text-zinc-500 absolute left-3 top-2.5" />
              <input
                type="text"
                required
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="Verification token"
                className="w-full bg-[#141722] border border-[#232838] rounded-lg pl-9 pr-3 py-2 text-zinc-100 font-mono focus:outline-none focus:border-blue-500"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold transition"
            >
              {loading ? "Verifying..." : "Verify Email"}
            </button>
          </form>
        )}

        {mode === "forgot" && (
          <form onSubmit={handleForgot} className="space-y-4 text-xs">
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Enter your registered email"
              className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100 focus:outline-none focus:border-blue-500"
            />
            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold transition"
            >
              {loading ? "Generating..." : "Send Reset Token"}
            </button>
          </form>
        )}

        {mode === "reset" && (
          <form onSubmit={handleReset} className="space-y-4 text-xs">
            <div className="space-y-1.5">
              <label className="text-zinc-300">Reset Token</label>
              <div className="relative">
                <KeyRound className="w-4 h-4 text-zinc-500 absolute left-3 top-2.5" />
                <input
                  type="text"
                  required
                  value={tokenInput}
                  onChange={(e) => setTokenInput(e.target.value)}
                  className="w-full bg-[#141722] border border-[#232838] rounded-lg pl-9 pr-3 py-2 text-zinc-100 font-mono"
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <label className="text-zinc-300">New Password</label>
              <input
                type="password"
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="w-full bg-[#141722] border border-[#232838] rounded-lg px-3 py-2 text-zinc-100"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold transition"
            >
              {loading ? "Updating..." : "Update Password"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
