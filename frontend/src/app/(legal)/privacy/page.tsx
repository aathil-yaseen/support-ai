import type { Metadata } from "next";

export const metadata: Metadata = { title: "Privacy Policy" };

export default function PrivacyPolicyPage() {
  return (
    <main className="min-h-screen bg-background px-6 py-12 text-foreground">
      <div className="mx-auto max-w-4xl">
        <h1 className="mb-2 text-4xl font-bold">Privacy Policy</h1>
        <p className="mb-8 text-sm text-muted-foreground">Last updated: December 21, 2026</p>

        <section className="space-y-6">
          <div>
            <h2 className="mb-2 text-2xl font-semibold">1. Introduction</h2>
            <p>
              SupportAI is an AI-powered customer support platform designed to help manage customer
              support requests, tickets, knowledge base information, and support conversations.
            </p>
          </div>

          <div>
            <h2 className="mb-2 text-2xl font-semibold">2. Information We Collect</h2>
            <p>
              Depending on how you use SupportAI, we may collect information such as your name,
              email address, phone number, support messages, ticket information, uploaded files,
              and, for security, the IP address and browser of account actions in the audit log.
            </p>
          </div>

          <div>
            <h2 className="mb-2 text-2xl font-semibold">3. How We Use Your Information</h2>
            <p>
              We use collected information to provide customer support, create and manage support
              tickets, respond to customer requests, and provide relevant information from our
              knowledge base.
            </p>
          </div>

          <div>
            <h2 className="mb-2 text-2xl font-semibold">4. AI Processing</h2>
            <p>
              When a workspace has AI features turned on, the text of tickets, chat messages and
              matching help articles is sent to OpenAI to triage requests, write summaries and reply
              drafts, and answer chat questions. If AI features are off, nothing is sent.
            </p>
          </div>

          <div>
            <h2 className="mb-2 text-2xl font-semibold">5. Data Security</h2>
            <p>
              We take reasonable measures to protect information processed through SupportAI.
              However, no internet-based service can guarantee absolute security.
            </p>
          </div>

          <div>
            <h2 className="mb-2 text-2xl font-semibold">6. Contact</h2>
            <p>
              If you have questions about this Privacy Policy or how your data is handled, please
              contact the SupportAI team.
            </p>
          </div>
        </section>
      </div>
    </main>
  );
}
