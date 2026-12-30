{
	"name": "PerformanceTestMemory",
	"version": "3.0",
	"roles": ["writer", "reader"],
	"spaces": [],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [
				{"name": "rightToDelete"}
			],
			"entities": [
				{
					"name": "Decision",
					"create": ["writer"],
					"attributes": [
						{"name": "decisionId", "write": ["writer"]},
						{"name": "workflow", "write": ["writer"]},
						{"name": "subject", "write": ["writer"]},
						{"name": "proposal", "write": ["writer"]},
						{"name": "proposedBy", "write": ["writer"]},
						{"name": "rationale", "write": ["writer"]},
						{"name": "alternatives", "write": ["writer"]},
						{"name": "status", "write": ["writer"]},
						{"name": "version", "write": ["writer"]},
						{"name": "terms", "write": ["writer"]},
						{"name": "appliedLessons", "write": ["writer"]}
					]
				},
				{
					"name": "Review",
					"create": ["writer"],
					"attributes": [
						{"name": "reviewId", "write": ["writer"]},
						{"name": "decisionId", "write": ["writer"]},
						{"name": "version", "write": ["writer"]},
						{"name": "reviewer", "write": ["writer"]},
						{"name": "role", "write": ["writer"]},
						{"name": "verdict", "write": ["writer"]},
						{"name": "note", "write": ["writer"]}
					]
				},
				{
					"name": "Objection",
					"create": ["writer"],
					"attributes": [
						{"name": "objectionId", "write": ["writer"]},
						{"name": "decisionId", "write": ["writer"]},
						{"name": "version", "write": ["writer"]},
						{"name": "raisedBy", "write": ["writer"]},
						{"name": "check", "write": ["writer"]},
						{"name": "reason", "write": ["writer"]},
						{"name": "blocking", "write": ["writer"]},
						{"name": "status", "write": ["writer"]},
						{"name": "resolution", "write": ["writer"]}
					]
				},
				{
					"name": "Outcome",
					"create": ["writer"],
					"attributes": [
						{"name": "outcomeId", "write": ["writer"]},
						{"name": "decisionId", "write": ["writer"]},
						{"name": "expected", "write": ["writer"]},
						{"name": "observed", "write": ["writer"]},
						{"name": "variance", "write": ["writer"]},
						{"name": "lesson", "write": ["writer"]}
					]
				},
				{
					"name": "Lesson",
					"create": ["writer"],
					"attributes": [
						{"name": "lessonId", "write": ["writer"]},
						{"name": "workflow", "write": ["writer"]},
						{"name": "check", "write": ["writer"]},
						{"name": "facts", "write": ["writer"]},
						{"name": "summary", "write": ["writer"]},
						{"name": "learnedFrom", "write": ["writer"]},
						{"name": "learnedBy", "write": ["writer"]}
					]
				}
			]
		}
	],
	"interactions": [
		{
			"name": "InteractionRoot",
			"interactions": [
				{"name": "DecisionProposed", "send": ["writer"], "parameters": ["decisionId", "subject", "version"]},
				{"name": "ReviewSubmitted", "send": ["writer"], "parameters": ["decisionId", "reviewer", "verdict"]},
				{"name": "ObjectionRaised", "send": ["writer"], "parameters": ["decisionId", "objectionId", "blocking"]},
				{"name": "DecisionFinalized", "send": ["writer"], "parameters": ["decisionId", "status"]},
				{"name": "OutcomeRecorded", "send": ["writer"], "parameters": ["decisionId", "outcomeId"]},
				{"name": "LessonRecorded", "send": ["writer"], "parameters": ["lessonId", "check"]},
				{
					"name": "AgentMessage",
					"send": ["writer"],
					"parameters": ["fromAgent", "toAgent", "decisionId", "kind", "text"]
				}
			]
		}
	]
}
