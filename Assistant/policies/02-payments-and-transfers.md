# Payments and Bank Transfers

## Sending a payment
You can send money from your FinNova account to any IBAN. You need the beneficiary's name and IBAN, the amount and the currency. The currency of the payment must be the same as the currency of your account.

- Payments to another FinNova account (an IBAN with our bank code 99900010) are settled instantly, 24 hours a day.
- Payments to other banks are sent through the payment network. They are usually credited at the receiving bank on the same business day.

## How a payment is processed
Every payment goes through the same steps:
1. SUBMITTED: we have received your payment.
2. Our risk check looks at your balance, your daily limit and our fraud rules.
3. APPROVED and then SETTLED: the money has left your account and you get a receipt.
4. If the risk check fails, the status is REJECTED and nothing is taken from your account.

If the payment details are wrong (for example an invalid IBAN or a wrong amount format), the payment is not created at all and the app asks you to correct the details.

We keep rejected payments in our records for audit purposes, so you can see them in your history together with the reason.

## Reasons for a rejected payment
- Not enough money (INSUFFICIENT_FUNDS): your balance is lower than the payment amount. Accounts cannot go below zero.
- Daily limit exceeded (DAILY_LIMIT_EXCEEDED): the payment would take you over your daily limit.
- Suspected fraud (FRAUD_SUSPECTED): our fraud check stopped the payment. See the section on fraud protection below.

## Daily payment limits
Each account has a daily limit for outgoing payments:
- EUR accounts: 2,000.00 EUR per day.
- HUF accounts: 800,000.00 HUF per day.

The limit counts all settled outgoing payments of the account on the same calendar day. Rejected payments do not count towards the limit. If you need a higher limit for a single large payment, contact FinNova support before you make the payment.

## Fraud protection (velocity check)
To protect you from account takeover, our fraud check counts how many payments were made from your account in a short time. If more than 5 payments are made from the same account within 10 minutes, the next payment is rejected as suspected fraud. Wait a few minutes and try again. If you did not make these payments yourself, contact FinNova support immediately and follow the security policy.

## Payment twice by mistake
The FinNova app gives every payment a unique key (idempotency key). If your connection drops and the app sends the same payment again, the money only moves once. You will not be charged twice for the same payment.

## Cancelling a payment
A payment that has been SETTLED cannot be cancelled by FinNova, because the money has already reached the beneficiary. Ask the beneficiary to send the money back. If you sent money to a wrong IBAN, contact FinNova support as soon as possible: we will ask the receiving bank to return it, but we cannot guarantee that the money comes back.
