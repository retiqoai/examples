{
	"name": "AgentMarketplaceMemory",
	"version": "4.0",
	"roles": ["proposer", "governance", "security", "analytics-lead", "procurement", "legal", "executor", "auditor"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "ServiceAgreement",
					"create": ["executor"],
					"attributes": [
						{"name": "agreementId", "write": ["executor"]},
						{"name": "decisionId", "write": ["executor"]},
						{"name": "provider", "write": ["executor"]},
						{"name": "serviceType", "write": ["executor"]},
						{"name": "price", "write": ["executor"]},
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
						{"name": "governance", "write": ["governance"]},
						{"name": "security", "write": ["security"]},
						{"name": "analyticsLead", "write": ["analytics-lead"]},
						{"name": "procurement", "write": ["procurement"]},
						{"name": "legal", "write": ["legal"]},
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
					"create": ["governance", "security", "analytics-lead", "procurement", "legal"],
					"attributes": [
						{"name": "reviewId", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "decisionId", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "version", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "reviewer", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "role", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "verdict", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "note", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]}
					]
				},
				{
					"name": "Objection",
					"create": ["governance", "security", "analytics-lead", "procurement", "legal"],
					"attributes": [
						{"name": "objectionId", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "decisionId", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "version", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "raisedBy", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "check", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "reason", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "blocking", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "status", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]},
						{"name": "resolution", "write": ["governance", "security", "analytics-lead", "procurement", "legal"]}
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
					"send": ["governance", "security", "analytics-lead", "procurement", "legal"],
					"parameters": ["decisionId", "reviewer", "verdict"]
				},
				{
					"name": "ObjectionRaised",
					"send": ["governance", "security", "analytics-lead", "procurement", "legal"],
					"parameters": ["decisionId", "objectionId", "blocking"]
				},
				{"name": "DecisionFinalized", "send": ["proposer"], "parameters": ["decisionId", "status"]},
				{"name": "OutcomeRecorded", "send": ["proposer"], "parameters": ["decisionId", "outcomeId"]},
				{"name": "LessonRecorded", "send": ["proposer"], "parameters": ["lessonId", "check"]},
				{
					"name": "AgentMessage",
					"send": ["proposer", "governance", "security", "analytics-lead", "procurement", "legal"],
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
					{"entity": "SignOff", "attribute": "governance", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "security", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "analyticsLead", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "procurement", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "legal", "equals": "APPROVE"},
					{
						"different_agents": [
							"SignOff.terms",
							"SignOff.governance",
							"SignOff.security",
							"SignOff.analyticsLead",
							"SignOff.procurement",
							"SignOff.legal"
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
			"name": "signAgreement",
			"intent": "sign_agreement",
			"roles": ["proposer"],
			"predicate": "everyReviewerSigned",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
