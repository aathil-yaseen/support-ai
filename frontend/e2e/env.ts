// Test-only values for the throwaway E2E database (never a real account).
export const API = "http://127.0.0.1:8020";
export const PASSWORD = process.env.E2E_PASSWORD ?? "e2e-demo-pass-7391";
export const PORTAL = "/portal/lumen-cloud";
export const OWNER = "owner@lumen.example.com";
export const AGENT = "sam@lumen.example.com";
export const CUSTOMER = "maria@customer.example.com";
