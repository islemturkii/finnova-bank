# QR payment content: what the standards do and what we use

Week 1 task (Member 2): read about the QR payment standards and decide the
content format of our QR codes before we build `POST /qr-payments` in week 2.

## 1. EPC QR code (SEPA credit transfer, "GiroCode")

Standard of the European Payments Council, document **EPC069-12** (v3.0, 2022).

- Plain text, one field per line: `BCD` (service tag), version `001`/`002`,
  character set (`1` = UTF-8), `SCT` (SEPA Credit Transfer), BIC, beneficiary
  name, IBAN, amount like `EUR12.50`, purpose, and then a structured reference
  **or** a free remittance text (not both).
- Error correction level fixed to **M**, QR version at most 13 (so the content
  stays small).
- Only EUR, and the payee is always an **IBAN**. The payer's banking app reads
  the code and fills in a normal SEPA transfer.
- No expiry, no "only once", no signature. The guideline expects the same data
  to be printed next to the code so the payer can compare it (for example on
  an invoice).
- For a shop or person showing a QR code at the point of sale the EPC points to
  a different document, **EPC 024-22**.

Example:

```
BCD
002
1
SCT

FinNova Demo Shop
HU94999000100000000000000001
EUR12.50


Invoice 2026-104
```

## 2. EMVCo Merchant-Presented Mode (MPM) QR

Standard of EMVCo (the card schemes), used by many national QR systems
(for example Pix in Brazil, PromptPay in Thailand, PayNow in Singapore).

- TLV format: every field is `ID` (2 digits) + `length` (2 digits) + `value`.
- Important IDs: `00` payload format (`01`), `01` static (`11`) or dynamic
  (`12`) code, `26`-`51` merchant account info of the scheme, `52` merchant
  category code, `53` currency as ISO 4217 number (`978` = EUR, `348` = HUF),
  `54` amount, `58` country, `59` merchant name, `60` city, `62` extra data
  (bill number, reference), `63` CRC-16 checksum, always last.
- The CRC only finds reading errors. Anyone can change the amount and compute
  a new CRC, so it is **not** a protection against tampering.

Example (shortened):

```
000201 010212 2630...(scheme data) 5204 5999 5303 978 5405 12.50 5802 HU 5917 FinNova Demo Shop 6008 Budapest 6304 A1B2
```

## 3. Hungary: MNB QR standard and qvik

The Hungarian central bank (MNB) published a QR data format for instant
payments (guideline from 2019, QR version `001`), so that every banking app
can read the same codes. Since September 2024 the **qvik** brand uses QR,
NFC and deeplinks to start an instant transfer. GIRO Zrt. runs the system.
The MNB codes also carry a validity time, which is closer to what we need than
EPC. We did not find the full field list in the time we had. If we want to
mention it in the final README, we have to read the MNB guideline PDF first.

## 4. Comparison for our use case

| What we need (PLAN.md section 3) | EPC QR | EMVCo MPM | MNB / qvik |
| --- | --- | --- | --- |
| Payee is a FinNova **wallet**, not an IBAN | no | yes (scheme data) | no |
| Valid 10 minutes only | no | no (only in scheme data) | yes, validity time |
| Can be paid only once | no | no | no |
| Signature against a changed amount | no | no (CRC only) | GIRO checks messages in its closed system |
| Works with EUR and HUF | EUR only | yes | made for HUF instant payments |
| Easy to build and debug for us | yes | medium (TLV + CRC) | no (needs certificates) |

None of them fits a closed-loop wallet with expiry and a signature. That is
normal: closed-loop wallets use their own format inside their own app, and the standards are for paying from **any** bank app.

## 5. Our decision

We use our **own short text format** with an HMAC signature, built in the same
line-based style as EPC so it stays easy to read:

```
FNQR|1|QR-7F3A9C21|WAL-DEMO0002|12.50|EUR|1792405860|9c1e5f0a7b2d48e6a3c0f9b1d2e4a6c8
```

| Position | Field | Example | Note |
| --- | --- | --- | --- |
| 1 | Service tag | `FNQR` | so the scanner knows it is our code |
| 2 | Version | `1` | lets us change the format later |
| 3 | QR request ID | `QR-7F3A9C21` | row in `qr_requests` |
| 4 | Receiver wallet | `WAL-DEMO0002` | |
| 5 | Amount | `12.50` | 2 decimals, same as our `Money` |
| 6 | Currency | `EUR` | |
| 7 | Expires at | `1792405860` | unix time, created + 10 minutes |
| 8 | Signature | 32 hex characters | HMAC-SHA256 of fields 1 to 7 joined with `\|`, first 16 bytes |

Rules for `POST /qr-payments/{qrId}/pay` (week 2):

1. Split the text, check the tag and the version.
2. Compute the HMAC again with the server secret and compare it with
   `hmac.compare_digest` (same as for the mock gateway in `API/gateway.py`). A changed amount gives a
   different HMAC, so the server refuses the code.
3. Load the `qr_requests` row and check that the amount, currency and wallet
   are the same as in the code (the database is the source of truth).
4. Refuse it if it is expired, not `PENDING` any more, or the payer is the
   receiver.

The note text is **not** in the code. The payer's page gets it, together with
the receiver's name, from `GET /qr-payments/{qrId}`. This keeps the QR code
small, so it scans well even from a laptop screen.

Only the server knows the secret, so only the server can check the signature.
The payer's browser cannot, and it does not need to: it always shows what the
server says before the payer confirms.

## Sources

- EPC069-12 v3.0, Quick Response Code: Guidelines to Enable the Data Capture for the Initiation of an SCT:
  https://europeanpaymentscouncil.eu/sites/default/files/kb/file/2022-09/EPC069-12%20v3.0%20Quick%20Response%20Code%20-%20Guidelines%20to%20Enable%20the%20Data%20Capture%20for%20the%20Initiation%20of%20an%20SCT_0.pdf
- Segno documentation, EPC QR codes (field layout and example): https://segno.readthedocs.io/en/stable/epc-qrcodes.html
- EMVCo QR Code Specification for Payment Systems, Merchant-Presented Mode: https://www.emvco.com/emv-technologies/qr-codes/
- MNB, instant payment guidelines and the QR code guideline (2019): https://www.mnb.hu/en/payments/instantpayments/guidelines
- qvik description by MBH Bank: https://www.mbhbank.com/retail/digital-services/Qvik-payment
