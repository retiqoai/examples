{
	"name": "TreasuryApprovalMemory",
	"version": "4.0",
	"roles": ["proposer", "controls", "treasury", "vendor-compliance", "executor", "auditor"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "PaymentRelease",
					"create": ["executor"],
					"attributes": [
						{"name": "paymentId", "write": ["executor"]},
						{"name": "decisionId", "write": ["executor"]},
						{"name": "invoiceRef", "write": ["executor"]},
						{"name": "payee", "write": ["executor"]},
						{"name": "amount", "write": ["executor"]},
						{"name": "currency", "write": ["executor"]},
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
						{"name": "controls", "write": ["controls"]},
						{"name": "treasury", "write": ["treasury"]},
						{"name": "vendorCompliance", "write": ["vendor-compliance"]},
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
					"create": ["controls", "treasury", "vendor-compliance"],
					"attributes": [
						{"name": "reviewId", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "decisionId", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "version", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "reviewer", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "role", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "verdict", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "note", "write": ["controls", "treasury", "vendor-compliance"]}
					]
				},
				{
					"name": "Objection",
					"create": ["controls", "treasury", "vendor-compliance"],
					"attributes": [
						{"name": "objectionId", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "decisionId", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "version", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "raisedBy", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "check", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "reason", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "blocking", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "status", "write": ["controls", "treasury", "vendor-compliance"]},
						{"name": "resolution", "write": ["controls", "treasury", "vendor-compliance"]}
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
					"send": ["controls", "treasury", "vendor-compliance"],
					"parameters": ["decisionId", "reviewer", "verdict"]
				},
				{
					"name": "ObjectionRaised",
					"send": ["controls", "treasury", "vendor-compliance"],
					"parameters": ["decisionId", "objectionId", "blocking"]
				},
				{"name": "DecisionFinalized", "send": ["proposer"], "parameters": ["decisionId", "status"]},
				{"name": "OutcomeRecorded", "send": ["proposer"], "parameters": ["decisionId", "outcomeId"]},
				{"name": "LessonRecorded", "send": ["proposer"], "parameters": ["lessonId", "check"]},
				{
					"name": "AgentMessage",
					"send": ["proposer", "controls", "treasury", "vendor-compliance"],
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
					{"entity": "SignOff", "attribute": "controls", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "treasury", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "vendorCompliance", "equals": "APPROVE"},
					{"different_agents": ["SignOff.terms", "SignOff.controls", "SignOff.treasury", "SignOff.vendorCompliance"]},
					{
						"not": {"entity": "SignOff", "attribute": "carriedOut", "equals": "yes"}
					}
				]
			}
		}
	],
	"lease_rules": [
		{
			"name": "settleInvoice",
			"intent": "settle_invoice",
			"roles": ["proposer"],
			"predicate": "everyReviewerSigned",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
