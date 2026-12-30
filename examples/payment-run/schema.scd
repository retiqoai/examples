{
	"name": "SupplierPaymentRun",
	"version": "2.0",
	"roles": ["intake", "matcher", "vendor-desk", "controller", "cfo", "treasury", "bank"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "Vendor",
					"create": ["vendor-desk"],
					"attributes": [
						{"name": "vendorId", "write": ["vendor-desk"]},
						{"name": "name", "write": ["vendor-desk"]},
						{"name": "account", "write": ["vendor-desk"]},
						{"name": "status", "write": ["vendor-desk"]}
					]
				},
				{
					"name": "PurchaseOrder",
					"create": ["matcher"],
					"attributes": [
						{"name": "poNumber", "write": ["matcher"]},
						{"name": "vendorId", "write": ["matcher"]},
						{"name": "amount", "write": ["matcher"]},
						{"name": "received", "write": ["matcher"]}
					]
				},
				{
					"name": "Invoice",
					"create": ["intake"],
					"attributes": [
						{"name": "invoiceNumber", "write": ["intake"]},
						{"name": "vendorId", "write": ["intake"]},
						{"name": "poNumber", "write": ["intake"]},
						{"name": "amount", "write": ["intake"]},
						{"name": "currency", "write": ["intake"]},
						{"name": "account", "write": ["intake"]},
						{"name": "match", "write": ["matcher"]},
						{"name": "matchNote", "write": ["matcher"]},
						{"name": "bankCheck", "write": ["vendor-desk"]},
						{"name": "bankNote", "write": ["vendor-desk"]},
						{"name": "approval", "write": ["controller"]},
						{"name": "approvalNote", "write": ["controller"]},
						{"name": "secondApproval", "write": ["cfo"]},
						{"name": "payment", "write": ["treasury"]},
						{"name": "paidBy", "write": ["treasury"]}
					]
				},
				{
					"name": "Payment",
					"create": ["bank"],
					"attributes": [
						{"name": "invoice", "write": ["bank"]},
						{"name": "vendorId", "write": ["bank"]},
						{"name": "amount", "write": ["bank"]},
						{"name": "account", "write": ["bank"]},
						{"name": "leaseId", "write": ["bank"]},
						{"name": "reference", "write": ["bank"]}
					]
				},
				{
					"name": "Exception",
					"create": ["matcher", "vendor-desk"],
					"attributes": [
						{"name": "invoice", "write": ["matcher", "vendor-desk"]},
						{"name": "kind", "write": ["matcher", "vendor-desk"]},
						{"name": "detail", "write": ["matcher", "vendor-desk"]},
						{"name": "raisedBy", "write": ["matcher", "vendor-desk"]}
					]
				}
			]
		}
	],
	"interactions": [
		{
			"name": "InteractionRoot",
			"interactions": [
				{"name": "VendorMessage", "send": ["intake"], "receive": ["vendor-desk"], "parameters": ["vendorId", "text"]},
				{
					"name": "PaymentInstruction",
					"send": ["treasury"],
					"receive": ["bank"],
					"parameters": ["invoice", "amount", "account", "leaseId", "leaseToken"]
				},
				{
					"name": "PaymentRefused",
					"send": ["bank"],
					"receive": ["treasury"],
					"parameters": ["invoice", "leaseId", "reason"]
				}
			]
		}
	],
	"predicates": [
		{
			"name": "invoiceIsPayable",
			"description": "Matched, bank details confirmed, approved (twice above 50,000), claimed by a payment agent, each by another agent, and not paid yet",
			"definition": {
				"all": [
					{"entity": "Invoice", "attribute": "match", "equals": "matched"},
					{"entity": "Invoice", "attribute": "bankCheck", "equals": "confirmed"},
					{"entity": "Invoice", "attribute": "approval", "equals": "approved"},
					{
						"any": [
							{"entity": "Invoice", "attribute": "amount", "lte": 50000},
							{
								"all": [
									{"entity": "Invoice", "attribute": "secondApproval", "equals": "approved"},
									{"different_agents": ["Invoice.approval", "Invoice.secondApproval", "Invoice.payment"]}
								]
							}
						]
					},
					{"entity": "Invoice", "attribute": "payment", "equals": "claimed"},
					{
						"different_agents": ["Invoice.amount", "Invoice.match", "Invoice.bankCheck", "Invoice.approval", "Invoice.payment"]
					}
				]
			}
		}
	],
	"lease_rules": [
		{
			"name": "payInvoice",
			"intent": "pay_invoice",
			"roles": ["treasury"],
			"predicate": "invoiceIsPayable",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
