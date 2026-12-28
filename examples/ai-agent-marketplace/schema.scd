{
	"name": "AgentMarketplaceMemory",
	"version": "3.0",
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
					"attributes": [
						{"name": "agreementId"},
						{"name": "decisionId"},
						{"name": "provider"},
						{"name": "serviceType"},
						{"name": "price"},
						{"name": "status"},
						{"name": "leaseId"}
					]
				},
				{
					"name": "SignOff",
					"attributes": [
						{"name": "decisionId"},
						{"name": "version"},
						{"name": "terms"},
						{"name": "governance"},
						{"name": "security"},
						{"name": "analyticsLead"},
						{"name": "procurement"},
						{"name": "legal"},
						{"name": "carriedOut"}
					]
				},
				{
					"name": "Decision",
					"attributes": [
						{"name": "decisionId"},
						{"name": "workflow"},
						{"name": "subject"},
						{"name": "proposal"},
						{"name": "proposedBy"},
						{"name": "rationale"},
						{"name": "alternatives"},
						{"name": "status"},
						{"name": "version"},
						{"name": "terms"},
						{"name": "appliedLessons"}
					]
				},
				{
					"name": "Review",
					"attributes": [
						{"name": "reviewId"},
						{"name": "decisionId"},
						{"name": "version"},
						{"name": "reviewer"},
						{"name": "role"},
						{"name": "verdict"},
						{"name": "note"}
					]
				},
				{
					"name": "Objection",
					"attributes": [
						{"name": "objectionId"},
						{"name": "decisionId"},
						{"name": "version"},
						{"name": "raisedBy"},
						{"name": "check"},
						{"name": "reason"},
						{"name": "blocking"},
						{"name": "status"},
						{"name": "resolution"}
					]
				},
				{
					"name": "Outcome",
					"attributes": [
						{"name": "outcomeId"},
						{"name": "decisionId"},
						{"name": "expected"},
						{"name": "observed"},
						{"name": "variance"},
						{"name": "lesson"}
					]
				},
				{
					"name": "Lesson",
					"attributes": [
						{"name": "lessonId"},
						{"name": "workflow"},
						{"name": "check"},
						{"name": "facts"},
						{"name": "summary"},
						{"name": "learnedFrom"},
						{"name": "learnedBy"}
					]
				}
			]
		}
	],
	"interactions": [
		{
			"name": "InteractionRoot",
			"interactions": [
				{
					"name": "DecisionProposed",
					"parameters": [
						"decisionId",
						"subject",
						"version"
					]
				},
				{
					"name": "ReviewSubmitted",
					"parameters": [
						"decisionId",
						"reviewer",
						"verdict"
					]
				},
				{
					"name": "ObjectionRaised",
					"parameters": [
						"decisionId",
						"objectionId",
						"blocking"
					]
				},
				{
					"name": "DecisionFinalized",
					"parameters": [
						"decisionId",
						"status"
					]
				},
				{
					"name": "OutcomeRecorded",
					"parameters": [
						"decisionId",
						"outcomeId"
					]
				},
				{
					"name": "LessonRecorded",
					"parameters": [
						"lessonId",
						"check"
					]
				},
				{
					"name": "AgentMessage",
					"parameters": [
						"fromAgent",
						"toAgent",
						"decisionId",
						"kind",
						"text"
					]
				},
				{
					"name": "ActionOrder",
					"parameters": [
						"decisionId",
						"signOff",
						"terms",
						"leaseId",
						"leaseToken"
					]
				},
				{
					"name": "ActionResult",
					"parameters": [
						"decisionId",
						"leaseId",
						"done",
						"detail"
					]
				}
			]
		}
	],
	"predicates": [
		{
			"name": "everyReviewerSigned",
			"description": "Each reviewer has signed this version of the decision, and it has not been carried out yet",
			"definition": {
				"all": [
					{"entity": "SignOff", "attribute": "governance", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "security", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "analyticsLead", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "procurement", "equals": "APPROVE"},
					{"entity": "SignOff", "attribute": "legal", "equals": "APPROVE"},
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
			"predicate": "everyReviewerSigned",
			"template": {
				"ttl_seconds": 60,
				"single_use": true,
				"max_uses": 1,
				"requires_consensus": false
			},
			"priority": 100
		}
	]
}
