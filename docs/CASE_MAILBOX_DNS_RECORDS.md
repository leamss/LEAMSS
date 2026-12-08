# Case Mailbox DNS Records Specification (For IT Team)
**System:** LEAMSS Case Mailbox System (Developer Brief Module M – Section 7)  
**Target Domain:** `cases.leamss.com` (Isolated sub-domain – primary `leamss.com` Google Workspace is untouched)  
**Date:** November 2026  
**Status:** Ready for IT configuration (Do not apply directly to production DNS without approval)

---

## 1. DNS Records to Add in Cloudflare / AWS Route 53

Add the following records to the DNS zone management for the dedicated case sub-domain:

| Record Type | Name / Host | Priority | Value / Destination | TTL | Purpose |
| :--- | :--- | :---: | :--- | :---: | :--- |
| **MX** | `cases.leamss.com.` | `10` | `inbound-smtp.ap-southeast-2.amazonaws.com.` | 300 | Directs inbound case mail to Amazon SES Sydney endpoint |
| **TXT** | `cases.leamss.com.` | - | `v=spf1 include:amazonses.com ~all` | 300 | SPF validation authorizing Amazon SES outbound transmitters |
| **CNAME** | `token1._domainkey.cases.leamss.com.` | - | `token1.dkim.amazonses.com.` | 300 | Amazon SES Easy DKIM token 1 (2048-bit signing) |
| **CNAME** | `token2._domainkey.cases.leamss.com.` | - | `token2.dkim.amazonses.com.` | 300 | Amazon SES Easy DKIM token 2 |
| **CNAME** | `token3._domainkey.cases.leamss.com.` | - | `token3.dkim.amazonses.com.` | 300 | Amazon SES Easy DKIM token 3 |
| **TXT** | `_dmarc.cases.leamss.com.` | - | `v=DMARC1; p=none; rua=mailto:dmarc-reports@leamss.com; ruf=mailto:dmarc-forensics@leamss.com; fo=1; pct=100` | 300 | DMARC reporting policy (move to `p=quarantine` after 4 clean weeks) |

---

## 2. Security & Architecture Notes for IT

1. **Sub-Domain Isolation**:
   - `cases.leamss.com` has completely separate MX and SPF records.
   - Staff email accounts hosted on Google Workspace (`user@leamss.com`) are entirely decoupled and unaffected.
2. **KMS Bucket Default Encryption**:
   - The private S3 inbound bucket is configured with AWS KMS Server-Side Encryption (`aws:kms`) as bucket default.
   - Client-side SES message encryption is disabled because our backend worker is Python-based.
3. **DMARC Staging Policy**:
   - Start with `p=none` for 4 weeks to collect aggregate reports (`rua`) and verify no legitimate portal emails are rejected.
   - Switch to `p=quarantine` once DKIM and SPF alignment is confirmed across all official government correspondence.
