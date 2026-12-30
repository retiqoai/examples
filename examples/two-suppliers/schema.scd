{
	"name": "PumpSkidOrder",
	"version": "1.0",
	"roles": ["buyer", "frame-supplier", "motor-supplier"],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [{"name": "rightToDelete"}],
			"entities": [
				{
					"name": "Order",
					"create": ["buyer"],
					"attributes": [
						{"name": "item", "write": ["buyer"]},
						{"name": "quantity", "write": ["buyer"]},
						{"name": "deliveryDate", "write": ["buyer"]},
						{"name": "framesDate", "write": ["frame-supplier"]},
						{"name": "framesAgreed", "write": ["frame-supplier"]},
						{"name": "motorsDate", "write": ["motor-supplier"]},
						{"name": "motorsAgreed", "write": ["motor-supplier"]},
						{"name": "placed", "write": ["buyer"]},
						{"name": "complete", "write": ["buyer"]}
					]
				},
				{
					"name": "FramesOffer",
					"create": ["frame-supplier"],
					"attributes": [
						{"name": "unitPrice", "write": ["frame-supplier"], "read": ["buyer", "frame-supplier"]},
						{"name": "earliestDate", "write": ["frame-supplier"], "read": ["buyer", "frame-supplier"]},
						{"name": "accepted", "write": ["buyer"], "read": ["buyer", "frame-supplier"]}
					]
				},
				{
					"name": "MotorsOffer",
					"create": ["motor-supplier"],
					"attributes": [
						{"name": "unitPrice", "write": ["motor-supplier"], "read": ["buyer", "motor-supplier"]},
						{"name": "earliestDate", "write": ["motor-supplier"], "read": ["buyer", "motor-supplier"]},
						{"name": "accepted", "write": ["buyer"], "read": ["buyer", "motor-supplier"]}
					]
				},
				{
					"name": "Delivery",
					"create": ["frame-supplier", "motor-supplier"],
					"attributes": [
						{"name": "part", "write": ["frame-supplier", "motor-supplier"]},
						{"name": "quantity", "write": ["frame-supplier", "motor-supplier"]},
						{"name": "shipped", "write": ["frame-supplier", "motor-supplier"]},
						{"name": "received", "write": ["buyer"]},
						{"name": "paid", "write": ["buyer"]}
					]
				}
			]
		}
	],
	"interactions": [{"name": "InteractionRoot", "interactions": []}],
	"predicates": [
		{
			"name": "everybodyCommitted",
			"description": "The buyer placed the order after both suppliers agreed to its date, and these are three companies",
			"definition": {
				"all": [
					{"entity": "Order", "attribute": "placed", "equals": "yes"},
					{"entity": "Order", "attribute": "framesAgreed", "equals": "yes"},
					{"entity": "Order", "attribute": "motorsAgreed", "equals": "yes"},
					{"different_companies": ["Order.placed", "Order.framesAgreed", "Order.motorsAgreed"]}
				]
			}
		},
		{
			"name": "goodsArrived",
			"description": "The supplier says it shipped, another company says it received, and it is not paid yet",
			"definition": {
				"all": [
					{"entity": "Delivery", "attribute": "shipped", "equals": "yes"},
					{"entity": "Delivery", "attribute": "received", "equals": "yes"},
					{"not": {"entity": "Delivery", "attribute": "paid", "equals": "yes"}},
					{"different_companies": ["Delivery.shipped", "Delivery.received"]}
				]
			}
		}
	],
	"lease_rules": [
		{
			"name": "startProduction",
			"intent": "start_production",
			"roles": ["frame-supplier", "motor-supplier"],
			"predicate": "everybodyCommitted",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		},
		{
			"name": "paySupplier",
			"intent": "pay_supplier",
			"roles": ["buyer"],
			"predicate": "goodsArrived",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
