# Take home challenge - GTM Engineer (Fresh grad)

Thanks for your interest in Secfix! This challenge is as close as we can get to your real job. Imagine it's your first week as our GTM Engineer: below is exactly what you'd get from our Head of GTM Strategy & Operations. Your job is to understand the problem, design the right system, build it and make it usable for our sales team.

We estimated this challenge to take about **4–8 hours**, but you are not on the clock and no one is tracking your time, so spend as much time as you feel is needed. You have **7 days** to submit.

## Context

Secfix helps SMB and mid-market companies in Europe, mainly Germany, Austria and Switzerland, get compliant with ISO 27001, TISAX and SOC 2. Our sales process works like this:

1. **BDRs** find the right companies and people, reach out and book a first call.
2. **AEs** run the first call and the demo, send a follow-up and close the deal.

Today, everyone builds their own lead lists, fixes data by hand and writes their own follow-ups. That takes hours every week, the quality varies a lot, and nothing scales when we hire more people. We want one central system our whole sales team runs on. You're the person building it.

## Starter kit

Everything you need is in this zip. **All data is fictional.** Please don't use real personal data. For Task 2, assume that today is **4 March 2026** (the day after the call).

secfix_gtme_starter_kit_vfinal.zip

## Task 1: Account and contact base for our BDRs

**Goal:** our BDRs open one list on Monday morning and know exactly whom to contact first.

**Inputs:** `ICP.md`, `companies.csv` (~3,000 messy companies), `personas.md`, `customers.csv`, `competitors.csv`, and the enrichment API in `enrichment_api/` (runs locally, behaves like a real data vendor, read its README).

**Our BDR team:** 3 BDRs. Each BDR can start about **25 new accounts per day** (multi-step sequence: email, LinkedIn, call), 4 days a week for new accounts. Keep this in mind when you decide what the list on Monday morning looks like.

**Build:**

- Clean the company list: one row per real company, ready to import into our CRM.
- Use the enrichment API to complete the data and find the right contacts, based on our personas.
- Prioritize the companies by ICP fit and show the reason in plain words.
- Next week there will be a new file: your system adds and updates, without duplicates and without overwriting good data.

**Output:** the account list and the contact list (CSV is fine).

## Task 2: Follow-up tool for our AEs

**Goal:** after every first call, any AE can create a follow-up email and a one-pager that are ready to send to the customer, without your help.

**The situation:** today every AE writes the follow-up by hand after each first call. Our Head of GTM Strategy & Operations wants that to change and sends you a brief, the way you'd get it in your first week. She also forwards two follow-ups our AEs sent after earlier calls as best practice, so you see what good looks like. Yesterday our AE Lena had a first call with Brandtwerk Software, a company from your Task 1 list; the recording is your test case.

**Inputs:**

- `followup_brief.md`: the brief from our Head of GTM Strategy & Operations (what the email and one-pager must contain, and the rules)
- `followup_examples/`: two follow-ups our AEs sent after earlier calls, as best practice (one in English, one in German)
- `call_transcript.md`: the recorded first call with Brandtwerk Software, as our meeting recorder exports it
- `onepager_template/`: our one-pager design (HTML → PDF, so you don't need to design anything)
- the company data from Task 1 and the enrichment API

**Build:**

- A tool with a simple interface (e.g. a small web app or a Slack command): the AE puts in the call transcript and the company, and gets back the email and the one-pager.
- It works for **any** call, not only this one. In the interview, we'll give you a new transcript and an AE will try it.
- The one-pager is as personalised as possible.
- Nothing is made up: every fact comes from the transcript or your data. Open points are marked for the AE.
- Automated checks on what the AI writes, and a review step where the AE approves before anything is sent.

**Output:** the email and the one-pager (PDF) for the call in the starter kit.

## Task 3: Launch the follow-up tool to the AEs

Your follow-up tool from Task 2 is only useful if the AEs use it. They are not technical.

- **Slack message** (max. 500 characters) to the AE team: what the tool does, why it helps them and what they should do now.
- **Loom** (max. 3 minutes) for the AEs: show how they go from a call to a ready-to-send email and one-pager. Speak to them, not to us.

## Overall guidelines (for all tasks)

- **One command** runs each task. A colleague can run and maintain it without you.
- **Run it twice in a row:** no duplicates and no unnecessary API calls.
- **When the API fails or limits you,** your pipeline keeps going and logs what happened.
- **Git repo** (GitHub or GitLab), no secrets in the repo. A private repo is fine: invite **lilian@secfix.com** as a collaborator (read access is enough) before you submit. Or make the repo public, whatever you prefer.
- **Python**, and we fully expect you to use AI tools. Tell us where you used an LLM in your system, where you chose plain code instead, and why.
- **Depth beats breadth.** If time runs short, decide what matters most and tell us what you'd do next.
- **Questions?** Reply to the email you received. Asking good questions is part of the job. If you can't wait for an answer, make an assumption and write it down.

## What to submit

- **Git repo** with your code and a README covering (if the repo is private, invite lilian@secfix.com as a collaborator - read access is enough):
    - how to run each task
    - an architecture overview (a simple diagram is enough)
    - the decisions and trade-offs you made, incl. what you left out and why
    - the assumptions you made
    - what breaks at 50,000 companies and how you'd fix it
    - what you'd build next and what impact it would have on our pipeline
    - which AI tools you used for which part
- **Task 1 output:** account list and contact list
- **Task 2 output:** email and one-pager for the call
- **Task 3:** Slack message to the AEs and Loom link

The README is required for everything technical (the points above). Your thoughts and process, the Slack message and the Loom link can go into the README or a separate Notion page, whatever you prefer.

## Notes

- We value your time: if you submit all deliverables (code and README, Task 1 and Task 2 outputs, Slack message and Loom), you get a **50 EUR** gift card as a thank-you and to cover your costs, e.g. for API credits. This applies independently of the outcome of the process.
- In the interview, we'll extend your solution live together, so be ready to explain and change any part of it.