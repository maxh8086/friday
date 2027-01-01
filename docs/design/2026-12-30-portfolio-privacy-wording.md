# Portfolio quotes: privacy page wording

Status: **published** to `gh-pages` on 30 December 2026 (commit `a24dfde`), approved by the owner. The published text differs from the proposal below: the Drive bullet names the sheet "Friday quotes" and says it holds none of the owner's holdings, and three additions were published with it (what is kept on the computer, how to remove the sheet, and one item on the home page). The pages on `gh-pages` are the current text.

Three passages change. Each old text is the exact text in `privacy.html`, with its line breaks as they appear there.

## 1. Drive bullet (under "What Friday asks Google for")

Old:

```html
  <li><strong>Drive, only files Friday creates:</strong> asked for a planned log sheet. Nothing uses it today.</li>
```

New:

```html
  <li><strong>Drive, only files Friday creates:</strong> one Google Sheet named by Friday, holding the ticker symbols of the companies you ask about and Google's price formulas. It holds no prices of its own and no holdings.</li>
```

## 2. Sharing paragraph, first sentence

Old:

```
Friday does not sell or share your Google data, and sends it nowhere but between your computer and Google. It never
```

New:

```
Friday does not sell or share your Google data, and sends it nowhere but between your computer and Google. When you ask about a company's price, the company's ticker symbol goes to the Google Sheet Friday creates in your Drive. Friday also downloads the securities lists (equity and ETF) from NSE, the National Stock Exchange of India; NSE sees the address of this computer, not your name or any of your data. It never
```

## 3. Sharing paragraph, closing sentence (no change needed)

"It never sends your calendar or mail to an online AI service" stays true: portfolio questions are answered by the local model on this computer only.

## Notes for the owner

- The page's "Last updated" date should change when this is published.
- The Drive bullet says "Google Sheet named by Friday". Confirm the sheet name before publishing if you want it stated.
- The spike found the Google Drive API disabled in the user's Cloud project; the sheet works without it. No new scope is added, so the permission list on the page does not change.
- The "What is kept" section is not changed here. The list of confirmed companies is stored on this computer only and is private.

## Stage 2: holdings backup (approved by the owner 2026-12-31; published 31 December 2026, `gh-pages` commit `63136ba`)

Add this bullet after the published Drive bullet:

```html
  <li><strong>Drive, portfolio backup:</strong> if you tell Friday your shares, it saves a copy in your Drive, in a file named "Friday portfolio backup.json". The file has your share names, quantities, prices you set and the last four digits of each demat account. It is not encrypted: anyone who can open your Drive can read it. You can delete it at any time.</li>
```

In "What is kept", add:

```
Your shares and price levels are also kept on this computer, encrypted for your Windows account.
```

In the sharing paragraph, delete the published sentences about downloading the securities lists from NSE ("Friday also downloads ... not your name or any of your data."). Friday no longer downloads them. The published sentence "When you ask about a company's price, the company's ticker symbol goes to the Google Sheet" stays true: the symbol of a new company goes there just before you confirm it.

The page's "Last updated" date changes when published.

## Broker sync

Published on `gh-pages` (commit `5433556`). The page's own text is the current wording.

## Price alerts and Zerodha prices (proposed, not published)

Add to the sharing section:

```
If you choose Zerodha for prices and sign in, the symbols of the companies you hold, watch or ask about are sent to Zerodha to read their prices. Friday only reads: she places no order and creates no alert in your broker account.
```

## CDSL mail: companies to follow (proposed, not published)

Publish only after the owner's yes.

Add under "What Friday asks Google for":

```html
  <li><strong>Gmail, CDSL transaction mail:</strong> only if you say "import demat mails" and allow it, Friday reads mail from CDSL with the subject "Transactions In Your Demat Account" from the last year, and afterwards checks once a day for new ones. The mails are read by program code on your computer; no AI model reads them.</li>
```

In "What is kept", add:

```
From CDSL mail Friday keeps company names, ISINs, what you chose for each company and the ids of the mails already read. It keeps no quantity, amount, date or account number from them. These are kept on this computer and are part of the portfolio backup in your Drive, which is not encrypted.
```

## Company news (proposed, not published)

Publish only after the owner's yes. Publishing to `gh-pages` is left to the owner.

Add to the sharing section:

```
Friday downloads the announcement feeds of the NSE, BSE and Economic Times, and, for your companies, the filing itself. Only filings from those exchanges' own addresses are read. When you ask for a filing's highlights, the text of that one filing is sent to Claude or ChatGPT, after you answer yes. Nothing else from your portfolio is sent.
```
