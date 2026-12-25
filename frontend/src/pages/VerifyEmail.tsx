import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { client } from "../api/client";

type Status = "verifying" | "success" | "error";

/** Target of the link in verification emails: /verify-email?token=... */
export function VerifyEmail() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token");
  const [status, setStatus] = useState<Status>(token ? "verifying" : "error");
  const requested = useRef(false);

  useEffect(() => {
    // Tokens are single-use; guard against StrictMode's double effect run.
    if (!token || requested.current) return;
    requested.current = true;
    client
      .post("/auth/verify-email", { token })
      .then(() => setStatus("success"))
      .catch(() => setStatus("error"));
  }, [token]);

  const content = {
    verifying: { title: "Verifying your email…", body: "This will only take a moment." },
    success: { title: "Email verified", body: "Thanks! Your email address is confirmed." },
    error: { title: "Link invalid or expired", body: "This verification link can't be used. You can request a new one from Settings." },
  }[status];

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-gradient-hero px-4">
      <div className="relative w-full max-w-sm rounded-2xl bg-white/80 backdrop-blur-xl border border-white/30 shadow-xl p-8 text-center animate-fade-in-up">
        <h2 className="mb-2 text-xl font-bold text-surface-900">{content.title}</h2>
        <p className="mb-6 text-sm text-surface-500">{content.body}</p>
        {status !== "verifying" && (
          <Link
            to="/"
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-primary px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-primary-500/30 transition-all duration-200"
          >
            Continue to Crackstack
          </Link>
        )}
      </div>
    </div>
  );
}
