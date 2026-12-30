{
	"name": "FederatedLearningMemory",
	"version": "4.0",
	"roles": ["proposer", "clinical-validation", "privacy", "clinical-governance", "executor", "auditor"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "ModelRelease",
					"create": ["executor"],
					"attributes": [
						{"name": "modelId", "write": ["executor"]},
						{"name": "decisionId", "write": ["executor"]},
						{"name": "round", "write": ["executor"]},
						{"name": "validationAuc", "write": ["executor"]},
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
						{"name": "clinicalValidation", "write": ["clinical-validation"]},
						{"name": "privacy", "write": ["privacy"]},
						{"name": "clinicalGovernance", "write": ["clinical-governance"]},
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
					"create": ["clinical-validation", "privacy", "clinical-governance"],
					"attributes": [
						{"name": "reviewId", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "decisionId", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "version", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "reviewer", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "role", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "verdict", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "note", "write": ["clinical-validation", "privacy", "clinical-governance"]}
					]
				},
				{
					"name": "Objection",
					"create": ["clinical-validation", "privacy", "clinical-governance"],
					"attributes": [
						{"name": "objectionId", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "decisionId", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "version", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "raisedBy", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "check", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "reason", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "blocking", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "status", "write": ["clinical-validation", "privacy", "clinical-governance"]},
						{"name": "resolution", "write": ["clinical-validation", "privacy", "clinical-governance"]}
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
					"send": ["clinical-validation", "privacy", "clinical-governance"],
					"parameters": ["decisionId", "reviewer", "verdict"]
				},
				{
					"name": "ObjectionRaised",
					"send": ["clinical-validation", "privacy", "clinical-governance"],
					"parameters": ["decisionId", "objectionId", "blocking"]
				},
				{"name": "DecisionFinalized", "send": ["proposer"], "parameters": ["decisionId", "status"]},
				{"name": "OutcomeRecorded", "send": ["proposer"], "parameters": ["decisionId", "outcomeId"]},
				{"name": "LessonRecorded", "send": ["proposer"], "parameters": ["lessonId", "check"]},
				{
					"name": "AgentMessage",
					"send": ["proposer", "clinical-validation", "privacy", "clinical-governance"],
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
					{"entity": "SignOff", "attribute": "clinicalValidation", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "privacy", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "clinicalGovernance", "equals": "APPROVE"},
					{
						"different_agents": ["SignOff.terms", "SignOff.clinicalValidation", "SignOff.privacy", "SignOff.clinicalGovernance"]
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
			"name": "releaseModel",
			"intent": "release_model",
			"roles": ["proposer"],
			"predicate": "everyReviewerSigned",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
