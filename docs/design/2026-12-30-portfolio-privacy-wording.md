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

## Stage 2: holdings backup (proposed 2026-12-31, NOT published)

The published Drive bullet says Friday makes one Google Sheet that holds none of the owner's holdings. Add this bullet after it:

```html
  <li><strong>Drive, backup file:</strong> once you add holdings, Friday keeps one file named "Friday portfolio backup.json" in your Drive. It holds the companies, the quantities with the last four digits of each demat account, your buy, sell and watch levels. It is plain text, without a passphrase, so anyone who can open your Drive can read it. Friday writes it after each change you confirm. You can delete it in Drive at any time.</li>
```

The "What is kept" section also needs: holdings and levels are stored on this computer, encrypted for your Windows account. The page's "Last updated" date changes when published.

The sentence about downloads in the sharing paragraph also needs BSE and the automatic refresh:

```
Once you use the portfolio, Friday downloads the securities lists from NSE (equity and ETF) and BSE about once a month on her own, and again when a company name is not found; each exchange sees the address of this computer, not your name or any of your data.
```
