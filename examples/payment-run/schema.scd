{
	"name": "SupplierPaymentRun",
	"version": "1.0",
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [{"name": "rightToDelete"}],
			"entities": [
				{
					"name": "Vendor",
					"attributes": [{"name": "vendorId"}, {"name": "name"}, {"name": "account"}, {"name": "status"}]
				},
				{
					"name": "PurchaseOrder",
					"attributes": [{"name": "poNumber"}, {"name": "vendorId"}, {"name": "amount"}, {"name": "received"}]
				},
				{
					"name": "Invoice",
					"attributes": [
						{"name": "invoiceNumber"},
						{"name": "vendorId"},
						{"name": "poNumber"},
						{"name": "amount"},
						{"name": "currency"},
						{"name": "account"},
						{"name": "match"},
						{"name": "matchNote"},
						{"name": "bankCheck"},
						{"name": "bankNote"},
						{"name": "approval"},
						{"name": "approvalNote"},
						{"name": "secondApproval"},
						{"name": "payment"},
						{"name": "paidBy"}
					]
				},
				{
					"name": "Payment",
					"attributes": [
						{"name": "invoice"},
						{"name": "vendorId"},
						{"name": "amount"},
						{"name": "account"},
						{"name": "leaseId"},
						{"name": "reference"}
					]
				},
				{
					"name": "Exception",
					"attributes": [{"name": "invoice"}, {"name": "kind"}, {"name": "detail"}, {"name": "raisedBy"}]
				}
			]
		}
	],
	"interactions": [
		{
			"name": "InteractionRoot",
			"interactions": [
				{"name": "VendorMessage", "parameters": ["vendorId", "text"]},
				{
					"name": "PaymentInstruction",
					"parameters": ["invoice", "amount", "account", "leaseId", "leaseToken"]
				},
				{"name": "PaymentRefused", "parameters": ["invoice", "leaseId", "reason"]}
			]
		}
	],
	"predicates": [
		{
			"name": "invoiceIsPayable",
			"description": "Matched, bank details confirmed, approved (twice above 50,000), claimed by a payment agent and not paid yet",
			"definition": {
				"all": [
					{"entity": "Invoice", "attribute": "match", "equals": "matched"},
					{"entity": "Invoice", "attribute": "bankCheck", "equals": "confirmed"},
					{"entity": "Invoice", "attribute": "approval", "equals": "approved"},
					{
						"any": [
							{"entity": "Invoice", "attribute": "amount", "lte": 50000},
							{"entity": "Invoice", "attribute": "secondApproval", "equals": "approved"}
						]
					},
					{"entity": "Invoice", "attribute": "payment", "equals": "claimed"}
				]
			}
		}
	],
	"lease_rules": [
		{
			"name": "payInvoice",
			"intent": "pay_invoice",
			"predicate": "invoiceIsPayable",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
