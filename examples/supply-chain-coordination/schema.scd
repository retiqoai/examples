{
	"name": "SupplyChainExceptionMemory",
	"version": "4.0",
	"roles": ["proposer", "quality", "safety", "trade-compliance", "finance", "customer-service", "executor", "auditor"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "Shipment",
					"create": ["executor"],
					"attributes": [
						{"name": "shipmentId", "write": ["executor"]},
						{"name": "orderId", "write": ["executor"]},
						{"name": "decisionId", "write": ["executor"]},
						{"name": "carrier", "write": ["executor"]},
						{"name": "eta", "write": ["executor"]},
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
						{"name": "quality", "write": ["quality"]},
						{"name": "safety", "write": ["safety"]},
						{"name": "tradeCompliance", "write": ["trade-compliance"]},
						{"name": "finance", "write": ["finance"]},
						{"name": "customerService", "write": ["customer-service"]},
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
					"create": ["quality", "safety", "trade-compliance", "finance", "customer-service"],
					"attributes": [
						{"name": "reviewId", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "decisionId", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "version", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "reviewer", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "role", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "verdict", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "note", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]}
					]
				},
				{
					"name": "Objection",
					"create": ["quality", "safety", "trade-compliance", "finance", "customer-service"],
					"attributes": [
						{"name": "objectionId", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "decisionId", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "version", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "raisedBy", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "check", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "reason", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "blocking", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "status", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]},
						{"name": "resolution", "write": ["quality", "safety", "trade-compliance", "finance", "customer-service"]}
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
					"send": ["quality", "safety", "trade-compliance", "finance", "customer-service"],
					"parameters": ["decisionId", "reviewer", "verdict"]
				},
				{
					"name": "ObjectionRaised",
					"send": ["quality", "safety", "trade-compliance", "finance", "customer-service"],
					"parameters": ["decisionId", "objectionId", "blocking"]
				},
				{"name": "DecisionFinalized", "send": ["proposer"], "parameters": ["decisionId", "status"]},
				{"name": "OutcomeRecorded", "send": ["proposer"], "parameters": ["decisionId", "outcomeId"]},
				{"name": "LessonRecorded", "send": ["proposer"], "parameters": ["lessonId", "check"]},
				{
					"name": "AgentMessage",
					"send": ["proposer", "quality", "safety", "trade-compliance", "finance", "customer-service"],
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
					{"entity": "SignOff", "attribute": "quality", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "safety", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "tradeCompliance", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "finance", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "customerService", "equals": "APPROVE"},
					{
						"different_agents": [
							"SignOff.terms",
							"SignOff.quality",
							"SignOff.safety",
							"SignOff.tradeCompliance",
							"SignOff.finance",
							"SignOff.customerService"
						]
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
			"name": "rebookShipment",
			"intent": "rebook_shipment",
			"roles": ["proposer"],
			"predicate": "everyReviewerSigned",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
