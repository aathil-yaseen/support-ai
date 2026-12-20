const ROLE_LABELS: Record<string, string> = { OWNER: "Owner", ADMIN: "Admin", AGENT: "Agent" };
const AVAILABILITY_LABELS: Record<string, string> = {
  ONLINE: "Online",
  AWAY: "Away",
  OFFLINE: "Offline",
};

export const roleLabel = (role: string) => ROLE_LABELS[role] ?? role;
export const availabilityLabel = (a: string) => AVAILABILITY_LABELS[a] ?? a;

export function initials(name: string) {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase())
      .join("") || "?"
  );
}

export function formatDateTime(iso: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(iso),
  );
}

export function formatDate(iso: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(iso));
}

/** Human labels for audit actions; unknown actions fall back to the raw code. */
const AUDIT_LABELS: Record<string, string> = {
  "analytics.tickets_exported": "Exported tickets as CSV",
  "auth.registered": "Created the workspace",
  "auth.login": "Signed in",
  "auth.logout": "Signed out",
  "auth.switch_org": "Switched to this workspace",
  "auth.refresh_reuse": "Reused session token detected (session revoked)",
  "auth.password_changed": "Changed password",
  "member.invited": "Invited a member",
  "member.invitation_revoked": "Revoked an invitation",
  "member.joined": "Joined the workspace",
  "member.updated": "Updated a member",
  "settings.updated": "Updated workspace settings",
  "knowledge.created": "Added a knowledge source",
  "knowledge.updated": "Edited a knowledge source",
  "knowledge.deleted": "Deleted a knowledge source",
};
export const auditLabel = (action: string) => AUDIT_LABELS[action] ?? action;
