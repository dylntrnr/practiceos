# Chrome Web Store listing: practiceOS Watcher

Copy for the Chrome Web Store developer dashboard, checked against what `content.js`, `background.js`,
`pagehook.js`, `popup.js` and `options.js` do in version 0.1.0. If the code changes what it collects or where
it sends it, update this file and the dashboard before uploading.

## Packaging and upload

```
extension/package.sh               # checks the manifest, writes dist/practiceos-watcher-<version>.zip
```

1. Bump `"version"` in `manifest.json` for every upload (the store refuses a version it has seen).
2. Developer dashboard → **Add new item** (first time) or the item → **Package** → **Upload new package**.
3. Fill in the tabs below: Store listing, Privacy practices, Distribution.
4. **Visibility: Unlisted** (anyone with the link can install; nobody finds it by search), or **Private** to a
   Google Workspace domain when the practice uses Workspace. Not Public: the extension is useless without
   a practiceOS server, and a private listing keeps review simpler.
5. Expect an in-depth review (often a week or more): the `<all_urls>` host permission and the data it
   collects both trigger one.

After it is published, IT can force-install it from the store with the `ExtensionInstallForcelist` policy and
the store's update URL (`EXTENSION_ID;https://clients2.google.com/service/update2/crx`), and preconfigure it
through managed storage as in [README.md](README.md#for-it-managed-install).

Still needed before the first submission (not in this repo):

- **Screenshots**: at least one, 1280x800 or 640x400 (the popup on a watched page, the settings page, the
  "learning from this page" pill).
- **Small promo tile**: 440x280 PNG.
- **A privacy policy URL**: a public page stating what is below under "Privacy policy (text to publish)".
- A verified publisher contact email on the developer account.

## Store listing

**Name:** practiceOS Watcher

**Summary** (manifest `description`, max 132 characters):
Learns front-desk jobs from how staff use the practice's web apps, and sends the steps only to your practice's practiceOS server.

**Category:** Productivity (Workflow & Planning)

**Language:** English

**Description:**

> practiceOS Watcher is the companion extension for practiceOS, open-source software that learns a medical
> practice's front-office work (referral faxes, insurance checks, estimates, patient texts) and takes it over one
> job at a time, with staff approving its work.
>
> Installed on front-desk computers, the Watcher records what staff do in the web apps the practice chooses
> (its EMR, payer portals, fax site) as short, structured steps: which page was opened, which button was
> clicked, which field was changed and to what. practiceOS turns those steps into the job's instructions and
> acceptance tests.
>
> It is built to be visible and limited:
>
> • It watches nothing until someone adds a site to its list. On every other site it does nothing.
> • A "practiceOS is learning from this page · pause" label sits in the corner of every watched page, and the
>   toolbar badge shows REC. One click pauses it for an hour.
> • It never records passwords, card numbers, one-time codes or Social Security numbers (those fields are
>   saved as "[not recorded]"), hidden form fields, keystrokes, mouse movement, screenshots or video.
> • It sends what it records only to the practice's own practiceOS server, at the address set in its settings,
>   and nowhere else. No analytics, no ads, no third parties, and no code loaded from the internet.
>
> You need a practiceOS server to use it. IT can preconfigure the server, token and watched sites for every
> computer through Chrome policy.

**Homepage URL / support URL:** the project's repository or the practice's IT contact.

## Single purpose (Privacy practices tab)

> Record the steps staff take in the web apps their medical practice chooses to watch, and send them to that
> practice's own practiceOS server so it can learn those front-office jobs.

## Permission justifications (Privacy practices tab)

**Host permission `<all_urls>`**

> The practice chooses which of its web apps to watch after install (its EMR, payer portals and fax site differ
> from practice to practice), and its practiceOS server runs at an address only the practice knows
> (localhost, a hostname on its network, or its own domain). Neither can be listed in the manifest in advance.
> The content script loads on pages but checks the practice's site list first and does nothing on a site that
> is not on it. Events are only ever sent to the one server address in the extension's settings. The host
> access also lets the popup read the current tab's hostname, to show whether that site is watched and to
> offer "Watch this site".

**`storage`**

> Keeps the settings (server address, token, device name, watched sites, pause state) and the queue of
> recorded steps waiting to be sent, in chrome.storage.local. Also reads chrome.storage.managed so IT can set
> the settings by policy.

**`unlimitedStorage`**

> The queue of unsent steps is capped at 5,000 by the extension itself. Without this permission a long server
> outage could hit Chrome's default storage quota first, and steps would be lost.

**`alarms`**

> A 30-second alarm wakes the service worker to send queued steps to the practice's server, and one alarm ends
> a one-hour pause on time.

**`scripting`**

> On watched sites only, injects the packaged file pagehook.js into the page so the extension notices URL
> changes that single-page web apps make with history.pushState/replaceState, which a content script cannot
> see. pagehook.js reads nothing and sends nothing; it only signals the content script that the URL changed.

**Remote code**

> No. All JavaScript is in the package. pagehook.js is a packaged file injected with
> chrome.scripting.executeScript({files: [...]}). Nothing uses eval, new Function or remote scripts.

## Data usage (Privacy practices tab)

Check these boxes. The data is collected only on sites the practice adds to the watch list, only while not
paused, and goes only to the practice's own server.

| Store category | Collected? | What, exactly |
|---|---|---|
| Personally identifiable information | **Yes** | Values typed or selected in form fields on watched sites (e.g. a patient's name, date of birth, address, phone, member id), up to 200 characters each |
| Health information | **Yes** | The same field values and page titles can include diagnoses, visit types, insurance and referral details shown in the EMR |
| Financial and payment information | **Yes** | Field values such as copays, charges and insurance amounts. Card numbers, CVV and fields named `card` are not recorded |
| Authentication information | **Yes** | Usernames typed into login forms on watched sites can be recorded. Passwords, one-time codes and fields named token/secret are never recorded |
| Personal communications | No | It does not read email or messages. (A message typed into a form field on a watched site would be recorded as a field value, up to 200 characters) |
| Location | No | |
| Web history | **Yes** | The hostname, URL path and page title of pages visited on watched sites only (no query strings) |
| User activity | **Yes** | Clicks on buttons and links (their label), field changes and form submissions on watched sites. No keystroke logging, mouse movement or scrolling |
| Website content | **Yes** | Page titles, button labels and field labels on watched sites |

Certifications (all three are true; check them):

- [x] I do not sell or transfer user data to third parties, outside of the approved use cases.
  *(The data goes only to the server the practice runs or contracts for; the developer never receives it.)*
- [x] I do not use or transfer user data for purposes that are unrelated to my item's single purpose.
- [x] I do not use or transfer user data to determine creditworthiness or for lending purposes.

### Privacy practices answer sheet (for reviewers' questions)

| Question | Answer |
|---|---|
| Where does data go? | Only to `POST {server}/v1/observe`, where `{server}` is the address set in the extension's settings or by IT policy. Default `http://localhost:8740`. Nothing is sent until a token is set |
| Does the developer receive any data? | No. There is no developer-run backend, analytics, crash reporting or telemetry |
| Is it encrypted in transit? | When the server address is https, yes. The settings page warns when a non-local address uses plain http |
| How long is it kept on the device? | Until sent; sent steps are deleted from chrome.storage.local. At most 5,000 wait; the oldest are dropped beyond that |
| How long on the server? | The practice's practiceOS server keeps it in `records/observed/`, under the practice's own retention policy as a HIPAA covered entity |
| Can users see it is running? | Yes: a label on every watched page, a REC badge on the toolbar, and the popup's status. Any user can pause it for an hour |
| Can users stop it? | Pause for an hour from the page label or popup; remove a site with "Stop watching this site"; or remove the extension. When IT sets the site list by policy, staff cannot change the list |
| Is it used for ads or sold? | No |
| Who is the user? | Staff of a medical practice, on practice-owned computers, under the practice's workforce policies |
| Is there remote code? | No |

## Privacy policy (text to publish)

Publish this, edited to name the publisher, at a public URL and enter it in the dashboard:

> **practiceOS Watcher privacy policy**
>
> practiceOS Watcher is used by medical practices on their own computers. It records what staff do in the web
> applications the practice chooses to watch (page addresses without query strings, page titles, the labels of
> buttons clicked, and the labels and values of form fields changed or submitted), only on those sites and only
> while not paused. It does not record passwords, card numbers, one-time codes, Social Security numbers, hidden
> form fields, keystrokes, mouse movement, screenshots or video.
>
> Recorded steps are kept briefly in the browser's extension storage and sent only to the practiceOS server
> whose address the practice sets in the extension. They are deleted from the browser once sent. The publisher
> of the extension does not receive, see, sell or share any of this data, and the extension contains no
> analytics or advertising.
>
> The data may include protected health information. The practice is responsible for it under HIPAA, including
> how long its server keeps it. Questions about a practice's data go to that practice. Questions about the
> extension: [contact email].
