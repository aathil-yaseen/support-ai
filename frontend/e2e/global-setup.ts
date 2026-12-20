import { execFileSync } from "node:child_process";
import path from "node:path";

import { API, OWNER, PASSWORD } from "./env";

/** Seed the demo workspace through the API, unless an earlier run already did. */
export default async function globalSetup() {
  const login = await fetch(`${API}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "supportai" },
    body: JSON.stringify({ email: OWNER, password: PASSWORD }),
  });
  if (login.ok) return;
  execFileSync(
    "uv",
    ["run", "python", "scripts/seed_demo.py", "--api", API, "--e2e-inbox", "--password", PASSWORD],
    { cwd: path.resolve(__dirname, "../../backend"), stdio: "inherit" },
  );
}
