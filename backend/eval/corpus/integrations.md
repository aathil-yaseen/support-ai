# Integrations and API

## Accounting software

Tallowbook can send invoices and payments to Xero and QuickBooks Online. Connect them in Settings > Integrations. Sync runs every 15 minutes; clients are matched by email address, and new clients are created in the accounting software when no match is found.

## Zapier

With the Zapier app you can start workflows when an invoice is created, sent or paid, for example to post a message in Slack or add a row to a spreadsheet.

## REST API

The API lets you create clients and invoices from your own software. Create an API key in Settings > Developers; keys are shown only once, so store them safely. Requests are limited to 120 per minute per workspace. API access is included on the Team and Business plans.

## Webhooks

Webhooks notify your server when invoices change state. Each request is signed with an HMAC-SHA256 signature in the Tallowbook-Signature header, which you should verify with your webhook secret. Failed deliveries are retried for up to 24 hours.
