"""Evaluation corpus — a small set of documents with clearly identifiable
facts, so retrieval recall and answer groundedness can actually be
checked against ground truth instead of eyeballed.

Each entry: filename -> raw text content. Kept as plain strings (not
real files on disk) so the eval harness can ingest them directly via
ingest_document() without needing a running object storage backend.

If you want to eval against YOUR real documents instead of this
synthetic set, swap this dict for your own {filename: text} pairs and
write a matching eval_questions.json (see eval/eval_questions.json for
the schema) with facts and filenames that actually match your content.
"""

CORPUS: dict[str, str] = {
    "refund-policy.txt": """
Refund Policy

Customers may request a full refund within 14 days of purchase,
provided the item is unused and in its original packaging. After 14
days, refunds are issued as store credit only, valid for 12 months.

Digital products and gift cards are non-refundable under any
circumstances. Refund requests must be submitted through the account
dashboard; refunds are processed within 5 to 7 business days and
returned to the original payment method.

Damaged or defective items are eligible for a full refund or free
replacement at any time within 90 days of purchase, no questions asked.
""",

    "shipping-policy.txt": """
Shipping Policy

All orders ship from our Port Harcourt warehouse within 2 business
days of payment confirmation. Standard domestic shipping takes 3 to 5
business days and costs 1500 naira for orders under 20000 naira; it is
free for orders above that amount.

International shipping is available to 12 countries and takes 7 to 14
business days. Customs fees, if any, are the responsibility of the
recipient. We do not currently ship to countries under international
sanctions.

Expedited shipping (1 to 2 business days) is available at checkout for
an additional 3000 naira and is only offered for domestic orders.
""",

    "warranty-policy.txt": """
Warranty Policy

All electronics purchased through our store carry a 12-month
manufacturer warranty covering defects in materials and workmanship.
The warranty does not cover accidental damage, liquid damage, or wear
from normal use.

To file a warranty claim, contact support with your order number and a
description of the issue within the warranty period. Approved claims
are resolved via repair, replacement, or store credit, at our
discretion, typically within 10 business days.

Extended warranties (an additional 12 or 24 months) can be purchased
at checkout for eligible electronics for an extra fee.
""",

    "account-security.txt": """
Account Security

We recommend enabling two-factor authentication (2FA) on your account
via the security settings page. Passwords must be at least 10
characters and are never stored in plain text.

If you suspect unauthorized access to your account, change your
password immediately and contact support. We will never ask for your
password via email or phone.

Accounts inactive for more than 24 months are automatically archived;
archived accounts can be restored by contacting support within 5 years
of archiving.
""",

    "billing-faq.txt": """
Billing FAQ

Subscriptions are billed monthly on the same calendar day as the
original signup date. If that day does not exist in a given month
(for example, the 31st), billing occurs on the last day of that month
instead.

You can cancel a subscription at any time from the billing page;
cancellation takes effect at the end of the current billing period, and
no partial refunds are issued for unused time. Failed payments are
retried automatically 3 times over 7 days before a subscription is
suspended.

We accept major debit and credit cards. We do not currently support
direct bank transfers or cryptocurrency payments.
""",

    "product-catalog.csv": """product_name,category,price_naira,stock_status
Wireless Mouse,Electronics,8500,in_stock
Mechanical Keyboard,Electronics,32000,in_stock
USB-C Hub,Electronics,15000,out_of_stock
Laptop Stand,Accessories,9000,in_stock
Noise Cancelling Headphones,Electronics,65000,in_stock
""",
}