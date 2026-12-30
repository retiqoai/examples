{
	"name": "EnterpriseProcurementMemory",
	"version": "4.0",
	"roles": ["proposer", "inventory", "quality", "vendor-management", "finance", "executor", "auditor"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "PurchaseOrder",
					"create": ["executor"],
					"attributes": [
						{"name": "orderId", "write": ["executor"]},
						{"name": "decisionId", "write": ["executor"]},
						{"name": "supplier", "write": ["executor"]},
						{"name": "sku", "write": ["executor"]},
						{"name": "quantity", "write": ["executor"]},
						{"name": "unitPrice", "write": ["executor"]},
						{"name": "status", "write": ["executor"]},
						{"name": "leaseId", "write": ["executor"]}
					]
				},
				{
					"name": "SignOff",
					"create": ["proposer"],
					"attributes": [
						{"name": "decisionId", "write": ["proposer"]},
						{"name": "version", "write": ["proposer"]},
						{"name": "terms", "write": ["proposer"]},
						{"name": "inventory", "write": ["inventory"]},
						{"name": "quality", "write": ["quality"]},
						{"name": "vendorManagement", "write": ["vendor-management"]},
						{"name": "finance", "write": ["finance"]},
						{"name": "carriedOut", "write": ["executor"]}
					]
				},
				{
					"name": "Decision",
					"create": ["proposer"],
					"attributes": [
						{"name": "decisionId", "write": ["proposer"]},
						{"name": "workflow", "write": ["proposer"]},
						{"name": "subject", "write": ["proposer"]},
						{"name": "proposal", "write": ["proposer"]},
						{"name": "proposedBy", "write": ["proposer"]},
						{"name": "rationale", "write": ["proposer"]},
						{"name": "alternatives", "write": ["proposer"]},
						{"name": "status", "write": ["proposer"]},
						{"name": "version", "write": ["proposer"]},
						{"name": "terms", "write": ["proposer"]},
						{"name": "appliedLessons", "write": ["proposer"]}
					]
				},
				{
					"name": "Review",
					"create": ["inventory", "quality", "vendor-management", "finance"],
					"attributes": [
						{"name": "reviewId", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "decisionId", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "version", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "reviewer", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "role", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "verdict", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "note", "write": ["inventory", "quality", "vendor-management", "finance"]}
					]
				},
				{
					"name": "Objection",
					"create": ["inventory", "quality", "vendor-management", "finance"],
					"attributes": [
						{"name": "objectionId", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "decisionId", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "version", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "raisedBy", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "check", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "reason", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "blocking", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "status", "write": ["inventory", "quality", "vendor-management", "finance"]},
						{"name": "resolution", "write": ["inventory", "quality", "vendor-management", "finance"]}
					]
				},
				{
					"name": "Outcome",
					"create": ["proposer"],
					"attributes": [
						{"name": "outcomeId", "write": ["proposer"]},
						{"name": "decisionId", "write": ["proposer"]},
						{"name": "expected", "write": ["proposer"]},
						{"name": "observed", "write": ["proposer"]},
						{"name": "variance", "write": ["proposer"]},
						{"name": "lesson", "write": ["proposer"]}
					]
				},
				{
					"name": "Lesson",
					"create": ["proposer"],
					"attributes": [
						{"name": "lessonId", "write": ["proposer"]},
						{"name": "workflow", "write": ["proposer"]},
						{"name": "check", "write": ["proposer"]},
						{"name": "facts", "write": ["proposer"]},
						{"name": "summary", "write": ["proposer"]},
						{"name": "learnedFrom", "write": ["proposer"]},
						{"name": "learnedBy", "write": ["proposer"]}
					]
				}
			]
		}
	],
	"interactions": [
		{
			"name": "InteractionRoot",
			"interactions": [
				{"name": "DecisionProposed", "send": ["proposer"], "parameters": ["decisionId", "subject", "version"]},
				{
					"name": "ReviewSubmitted",
					"send": ["inventory", "quality", "vendor-management", "finance"],
					"parameters": ["decisionId", "reviewer", "verdict"]
				},
				{
					"name": "ObjectionRaised",
					"send": ["inventory", "quality", "vendor-management", "finance"],
					"parameters": ["decisionId", "objectionId", "blocking"]
				},
				{"name": "DecisionFinalized", "send": ["proposer"], "parameters": ["decisionId", "status"]},
				{"name": "OutcomeRecorded", "send": ["proposer"], "parameters": ["decisionId", "outcomeId"]},
				{"name": "LessonRecorded", "send": ["proposer"], "parameters": ["lessonId", "check"]},
				{
					"name": "AgentMessage",
					"send": ["proposer", "inventory", "quality", "vendor-management", "finance"],
					"parameters": ["fromAgent", "toAgent", "decisionId", "kind", "text"]
				},
				{
					"name": "ActionOrder",
					"send": ["proposer"],
					"receive": ["executor"],
					"parameters": ["decisionId", "signOff", "terms", "leaseId", "leaseToken"]
				},
				{
					"name": "ActionResult",
					"send": ["executor"],
					"receive": ["proposer"],
					"parameters": ["decisionId", "leaseId", "done", "detail"]
				}
			]
		}
	],
	"predicates": [
		{
			"name": "everyReviewerSigned",
			"description": "Each reviewer has signed this version of the decision, all of them and the proposer are different agents, and it has not been carried out yet",
			"definition": {
				"all": [
					{"entity": "SignOff", "attribute": "inventory", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "quality", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "vendorManagement", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "finance", "equals": "APPROVE"},
					{
						"different_agents": ["SignOff.terms", "SignOff.inventory", "SignOff.quality", "SignOff.vendorManagement", "SignOff.finance"]
					},
					{
						"not": {"entity": "SignOff", "attribute": "carriedOut", "equals": "yes"}
					}
				]
			}
		}
	],
	"lease_rules": [
		{
			"name": "placeOrder",
			"intent": "place_order",
			"roles": ["proposer"],
			"predicate": "everyReviewerSigned",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
