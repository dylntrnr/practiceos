# Business Associate Agreement (template)

> **Template, not legal advice. Have a healthcare attorney review before use.**

How to use this template:

- Blanks look like `[[BLANK: what goes here]]`. Every blank must be filled or deleted before signing.
- Choices look like `[[CHOOSE: option A / option B]]`. Pick one.
- Notes for the drafter look like `> Drafting note:` and must be deleted before signing.
- State law may add duties (for example shorter breach deadlines or stricter rules for some records). Your
  attorney should check.

> Drafting note: This is for a practice that uses practiceOS hosted by someone else. If the practice
> self-hosts, it does not need this agreement with the open-source project. It needs BAAs with its own vendors
> instead (see [subprocessors.md](subprocessors.md)).

---

**Business Associate Agreement**

This Business Associate Agreement ("Agreement") is made on `[[BLANK: date]]` ("Effective Date") between:

- **Covered Entity:** `[[BLANK: practice legal name]]`, `[[BLANK: entity type and state]]`, with its principal
  office at `[[BLANK: address]]` ("Practice"); and
- **Business Associate:** `[[BLANK: host legal name]]`, `[[BLANK: entity type and state]]`, with its principal
  office at `[[BLANK: address]]` ("Host").

This Agreement is part of `[[BLANK: name and date of the underlying services agreement]]` ("Services
Agreement"). If the two conflict on the handling of PHI, this Agreement controls.

## 1. Definitions

Terms used here and not defined have the meanings given in HIPAA, the HITECH Act, and their regulations at 45
C.F.R. Parts 160 and 164 (together, "HIPAA Rules"), including: Breach, Data Aggregation, Designated Record Set,
Disclosure, Health Care Operations, Individual, Minimum Necessary, Notice of Privacy Practices, Required By Law,
Secretary, Security Incident, Subcontractor, Unsecured Protected Health Information, and Use.

- **"PHI"** means Protected Health Information, including Electronic PHI, that Host creates, receives,
  maintains or transmits for or on behalf of Practice.
- **"Service"** means the hosted practiceOS service described in the Services Agreement: an AI agent that
  performs front-office work for Practice, including referral fax intake, insurance eligibility checks, patient
  cost estimates, and patient texts and calls, together with its web app and the watcher browser extension.
- **"Practice Instance"** means the home directory, process, logins and stored data that Host runs for
  Practice alone, including the `records/` and `inbox/` directories.

## 2. Permitted uses and disclosures

2.1 Host may use and disclose PHI only to perform the Service for Practice, as described in the Services
Agreement and this Agreement, or as Required By Law.

2.2 The Service includes these uses. Host may:

- (a) receive referral faxes, read them, and create or update patient charts in Practice's EMR;
- (b) send eligibility inquiries to payers through a clearinghouse or payer portal and store the responses;
- (c) compute patient cost estimates from eligibility data and Practice's fee schedule;
- (d) send appointment, welcome, reminder and cost-estimate texts and calls to patients, without clinical
  detail;
- (e) receive structured records of staff activity from the watcher extension, and use them only to learn how
  Practice does its work;
- (f) send PHI to an AI model provider, under a BAA, to perform (a) through (e);
- (g) keep the audit log, sessions, backups and other records listed in
  [retention-and-incidents.md](retention-and-incidents.md).

2.3 Host may use PHI for its own proper management and administration, or to carry out its legal
responsibilities, only as allowed by 45 C.F.R. 164.504(e)(4). Host may disclose PHI for those purposes only if
the disclosure is Required By Law, or Host gets reasonable written assurance from the recipient that it will
keep the PHI confidential, use or disclose it only as Required By Law or for the purpose it was disclosed, and
tell Host of any breach of confidentiality.

2.4 Data Aggregation. `[[CHOOSE: Host may not aggregate Practice's PHI with PHI of other covered entities. /
Host may provide Data Aggregation services relating to Practice's Health Care Operations only as follows:
[[BLANK: describe]].]]`

> Drafting note: practiceOS plans an opt-in network of shared billing lessons across practices (see
> hosting.md, "Not built yet"). If the host will offer it, describe it here, say that only de-identified
> lessons are shared, and require Practice's written opt-in.

2.5 De-identification. `[[CHOOSE: Host may not de-identify PHI. / Host may de-identify PHI under 45 C.F.R.
164.514(a)-(c), and may use de-identified data only for: [[BLANK: purposes]].]]`

2.6 Host will not use AI model inputs or outputs containing PHI to train any model, and will require the same of
its model provider. `[[BLANK: adjust if the parties agree otherwise]]`

2.7 Host will not sell PHI, and will not use or disclose PHI for marketing.

2.8 Minimum necessary. Host will request, use and disclose only the minimum PHI needed for the purpose. In
particular, texts and calls to patients will not include a diagnosis, a test result, or other clinical detail.

2.9 Host will not use or disclose PHI in a way that would violate Subpart E of 45 C.F.R. Part 164 if done by
Practice, except as allowed by section 2.3 and 2.4.

## 3. Safeguards

3.1 Host will use appropriate administrative, physical and technical safeguards, and comply with Subpart C of
45 C.F.R. Part 164 (the Security Rule) for Electronic PHI, to prevent use or disclosure other than as this
Agreement allows.

3.2 At a minimum Host will:

- (a) keep each Practice Instance separate from other practices' instances, with its own home directory,
  process and logins;
- (b) store all PHI on encrypted volumes (encryption at rest) and use TLS for all network traffic carrying PHI;
- (c) keep PHI only in the Practice Instance's `records/` and `inbox/` directories, with access restricted to
  the service account, and never in source control;
- (d) keep the audit log at `records/audit.jsonl` for each Practice Instance, and make it available to Practice
  on request;
- (e) not run the Service on Practice's real data unless BAAs are in place with every Subcontractor in the data
  path;
- (f) give Practice a separate login for each person, revoke a login within `[[BLANK: e.g. 1 business day]]`
  of Practice's request, and revoke any login Host believes is compromised at once;
- (g) keep backups, encrypted, and test a restore at least `[[BLANK: e.g. once a quarter]]`;
- (h) do a written risk assessment at least once a year and after any major change to the Service;
- (i) train its workforce on HIPAA before they access PHI, and at least once a year after;
- (j) `[[BLANK: any other agreed safeguards, e.g. SOC 2, per-practice OS users, MFA for host staff]]`.

3.3 Ladder. Host will not move any job of the Service to a more autonomous stage ("shadow", "draft" or "do").
Only Practice's designated physician, or a person Practice names in writing, may do so.

## 4. Reporting

4.1 Host will report to Practice any use or disclosure of PHI not allowed by this Agreement, any Breach of
Unsecured PHI, and any Security Incident, as follows:

| Event | Host notifies Practice | How |
|---|---|---|
| Breach of Unsecured PHI, or a suspected one | Without unreasonable delay, and no later than `[[BLANK: e.g. 5 business days]]` after discovery. HIPAA's outer limit is 60 calendar days. | `[[BLANK: phone and email of Practice's privacy officer]]`, then in writing |
| Use or disclosure not allowed by this Agreement that is not a Breach | Within `[[BLANK: e.g. 10 business days]]` of discovery | In writing |
| Successful Security Incident | Within `[[BLANK: e.g. 5 business days]]` of discovery | In writing |
| Unsuccessful Security Incidents (pings, port scans, blocked logins and the like) | This section is notice of them. No further report is needed unless Practice asks. | |

4.2 A Breach is treated as discovered on the first day it is known to Host, or would have been known with
reasonable diligence, to any employee, officer or agent of Host other than the person who committed it.

4.3 The notice will include, as far as known and supplemented as more is learned: what happened, the dates of
the event and its discovery, each Individual affected (by chart id where possible), the kinds of PHI involved,
what Host has done to contain it and reduce harm, and a contact at Host. It will include the relevant
`records/audit.jsonl` entries.

4.4 Host will cooperate with Practice's investigation. `[[CHOOSE: Practice / Host]]` will notify affected
Individuals, the Secretary and the media where required, and `[[CHOOSE: Host will reimburse Practice's
reasonable costs of notification and mitigation when the Breach was caused by Host or its Subcontractors /
costs will be handled as set out in the Services Agreement]]`.

4.5 Host will mitigate, as far as practicable, any harmful effect it knows of from a use or disclosure of PHI
in violation of this Agreement.

## 5. Subcontractors

5.1 Host will make sure every Subcontractor that creates, receives, maintains or transmits PHI on Host's
behalf agrees in writing, in a business associate agreement, to the same restrictions, conditions and
requirements that apply to Host under this Agreement, as required by 45 C.F.R. 164.502(e)(1)(ii) and
164.308(b)(2).

5.2 Host's Subcontractors as of the Effective Date are listed in Exhibit A. Host will give Practice
`[[BLANK: e.g. 30 days']]` written notice before adding or replacing a Subcontractor that will handle PHI.
`[[CHOOSE: Practice may object, and if the parties cannot agree, Practice may terminate without penalty. /
Notice only.]]`

5.3 Host is responsible to Practice for its Subcontractors' acts and omissions with respect to PHI as if they
were Host's own.

## 6. Individuals' rights

6.1 Access. Within `[[BLANK: e.g. 10 business days]]` of Practice's request, Host will make PHI in a
Designated Record Set available to Practice, or as Practice directs to an Individual, so Practice can meet 45
C.F.R. 164.524. If the PHI is held electronically, Host will provide it in electronic form.

> Drafting note: For most practices, the EMR is the Designated Record Set. practiceOS also holds copies of
> referral faxes, eligibility responses, estimates and texts in `records/`. The parties should agree which of
> these are part of the Designated Record Set.

6.2 Amendment. Within `[[BLANK: e.g. 10 business days]]` of Practice's request, Host will make any amendment
to PHI in a Designated Record Set that Practice directs under 45 C.F.R. 164.526.

6.3 Accounting of disclosures. Host will record the disclosures Practice would need to account for under 45
C.F.R. 164.528, and within `[[BLANK: e.g. 10 business days]]` of Practice's request give Practice what it
needs to respond. The `records/audit.jsonl` log and the outbox record (`records/outbox.jsonl`) are part of
this record.

6.4 If an Individual asks Host directly for access, amendment or an accounting, Host will forward the request
to Practice within `[[BLANK: e.g. 5 business days]]` and will not respond itself unless Practice directs.

6.5 Restrictions and confidential communications. Host will follow any restriction or confidential
communication request that Practice agrees to under 45 C.F.R. 164.522 and tells Host about in writing. This
includes a patient's request not to be texted, which the Service records as an opt-out.

## 7. Practice's obligations

7.1 Practice will tell Host of any limit in its Notice of Privacy Practices, any change in or revocation of an
Individual's permission, and any restriction it agrees to, to the extent it affects Host's use or disclosure of
PHI.

7.2 Practice will not ask Host to use or disclose PHI in a way not allowed of Practice under the HIPAA Rules.

7.3 Practice will name, in writing, the physician who may move jobs on the ladder and approve acceptance tests,
and will tell Host when that changes.

7.4 Practice will give staff the watcher notice and keep their signed acknowledgments.

## 8. Books and records

Host will make its internal practices, books and records relating to PHI available to the Secretary to
determine compliance with the HIPAA Rules.

## 9. Term and termination

9.1 This Agreement starts on the Effective Date and lasts until the Services Agreement ends and all PHI is
returned or destroyed under section 9.4.

9.2 If Practice learns that Host has materially breached this Agreement, Practice will give Host written
notice and `[[BLANK: e.g. 30 days]]` to cure. If Host does not cure, Practice may terminate this Agreement and
the Services Agreement. If cure is not possible, Practice may terminate at once.

9.3 If Host learns of a pattern of activity or practice by Practice that materially breaches Practice's
obligations under this Agreement, the same cure and termination rights apply to Host.

9.4 Return or destruction. Within `[[BLANK: e.g. 30 days]]` after termination, Host will:

- (a) give Practice an export of its PHI held in the Practice Instance (`records/` and `inbox/`) in a readable
  format, `[[CHOOSE: whether or not Practice asks / if Practice asks in writing within [[BLANK: e.g. 15
  days]]]]`;
- (b) then destroy all PHI in the Practice Instance, in backups as they age out (no later than
  `[[BLANK: e.g. 90 days]]` after termination), and held by Subcontractors;
- (c) revoke all of Practice's logins and watcher tokens; and
- (d) give Practice a written certificate of destruction signed by an officer of Host.

Host keeps no copy of the PHI. If returning or destroying some PHI is not feasible, Host will tell Practice why,
extend the protections of this Agreement to that PHI, and limit further use and disclosure to the purposes that
make return or destruction infeasible, for as long as Host keeps it.

> Drafting note: The practice's skills, specs and memory (the git-tracked part of the home) contain no PHI by
> design. Agree whether the host gives those to the practice at the end too. They are the practice's
> accumulated know-how.

9.5 Sections 4, 6, 8 and 9.4 survive termination.

## 10. Miscellaneous

10.1 Amendment. The parties will amend this Agreement as needed to comply with changes in the HIPAA Rules.

10.2 Interpretation. Any ambiguity will be resolved to permit compliance with the HIPAA Rules.

10.3 No third-party beneficiaries. Nothing here gives any right to anyone other than the parties.

10.4 Indemnification. `[[BLANK: if any, or refer to the Services Agreement]]`

10.5 Governing law. `[[BLANK: state]]`

10.6 Notices. Notices under this Agreement go to:

- Practice: `[[BLANK: name, title, address, email, phone]]`
- Host: `[[BLANK: name, title, address, email, phone]]`

## Signatures

| | Practice | Host |
|---|---|---|
| Signature | | |
| Name | `[[BLANK]]` | `[[BLANK]]` |
| Title | `[[BLANK]]` | `[[BLANK]]` |
| Date | `[[BLANK]]` | `[[BLANK]]` |

## Exhibit A: Subcontractors as of the Effective Date

Fill this in from [subprocessors.md](subprocessors.md). One row per vendor.

| Vendor | What it does | PHI it sees | BAA signed (date) |
|---|---|---|---|
| `[[BLANK]]` | AI model | Everything the agent reads in a task | `[[BLANK]]` |
| `[[BLANK]]` | Hosting / servers | All PHI at rest | `[[BLANK]]` |
| `[[BLANK]]` | Fax | Referral faxes | `[[BLANK]]` |
| `[[BLANK]]` | Texts and calls | Patient phone numbers and message text | `[[BLANK]]` |
| `[[BLANK]]` | Eligibility clearinghouse | Patient identifiers and coverage | `[[BLANK]]` |
| `[[BLANK]]` | Backups | All PHI at rest | `[[BLANK]]` |
