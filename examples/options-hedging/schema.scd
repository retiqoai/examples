{
	"name": "OptionsHedgingMemory",
	"version": "4.0",
	"roles": ["proposer", "compliance", "risk", "volatility", "execution", "executor", "auditor"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "HedgeOrder",
					"create": ["executor"],
					"attributes": [
						{"name": "orderId", "write": ["executor"]},
						{"name": "decisionId", "write": ["executor"]},
						{"name": "underlying", "write": ["executor"]},
						{"name": "structure", "write": ["executor"]},
						{"name": "expiry", "write": ["executor"]},
						{"name": "contracts", "write": ["executor"]},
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
						{"name": "compliance", "write": ["compliance"]},
						{"name": "risk", "write": ["risk"]},
						{"name": "volatility", "write": ["volatility"]},
						{"name": "execution", "write": ["execution"]},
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
					"create": ["compliance", "risk", "volatility", "execution"],
					"attributes": [
						{"name": "reviewId", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "decisionId", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "version", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "reviewer", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "role", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "verdict", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "note", "write": ["compliance", "risk", "volatility", "execution"]}
					]
				},
				{
					"name": "Objection",
					"create": ["compliance", "risk", "volatility", "execution"],
					"attributes": [
						{"name": "objectionId", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "decisionId", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "version", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "raisedBy", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "check", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "reason", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "blocking", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "status", "write": ["compliance", "risk", "volatility", "execution"]},
						{"name": "resolution", "write": ["compliance", "risk", "volatility", "execution"]}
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
					"send": ["compliance", "risk", "volatility", "execution"],
					"parameters": ["decisionId", "reviewer", "verdict"]
				},
				{
					"name": "ObjectionRaised",
					"send": ["compliance", "risk", "volatility", "execution"],
					"parameters": ["decisionId", "objectionId", "blocking"]
				},
				{"name": "DecisionFinalized", "send": ["proposer"], "parameters": ["decisionId", "status"]},
				{"name": "OutcomeRecorded", "send": ["proposer"], "parameters": ["decisionId", "outcomeId"]},
				{"name": "LessonRecorded", "send": ["proposer"], "parameters": ["lessonId", "check"]},
				{
					"name": "AgentMessage",
					"send": ["proposer", "compliance", "risk", "volatility", "execution"],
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
					{"entity": "SignOff", "attribute": "compliance", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "risk", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "volatility", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "execution", "equals": "APPROVE"},
					{
						"different_agents": ["SignOff.terms", "SignOff.compliance", "SignOff.risk", "SignOff.volatility", "SignOff.execution"]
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
			"name": "placeHedge",
			"intent": "place_hedge",
			"roles": ["proposer"],
			"predicate": "everyReviewerSigned",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
