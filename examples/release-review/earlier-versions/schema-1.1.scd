{
	"name": "ReleaseReview",
	"version": "1.1",
	"roles": ["developer", "validation", "reviewer", "registry"],
	"entities": [
		{
			"name": "ObjectRoot",
			"attributes": [{"name": "rightToDelete"}],
			"entities": [
				{
					"name": "Release",
					"create": ["developer"],
					"attributes": [
						{"name": "version", "write": ["developer"]},
						{"name": "mode", "write": ["developer"]},
						{"name": "changes", "write": ["developer"]},
						{"name": "sitesValidated", "write": ["validation"]},
						{"name": "report", "write": ["validation"]},
						{"name": "findings", "write": ["reviewer"]},
						{"name": "review", "write": ["reviewer"]},
						{"name": "released", "write": ["registry"]}
					]
				}
			]
		}
	],
	"interactions": [
		{
			"name": "InteractionRoot",
			"interactions": [
				{"name": "ReleaseOrder", "send": ["developer"], "receive": ["registry"], "parameters": ["release", "leaseId", "leaseToken"]},
				{"name": "ReleaseResult", "send": ["registry"], "receive": ["developer"], "parameters": ["leaseId", "refusedBecause"]}
			]
		}
	],
	"predicates": [
		{
			"name": "mayBeReleased",
			"description": "Another company wrote down its findings and approved the release. It was validated at 3 sites, or runs in shadow mode only. It has not been released yet",
			"definition": {
				"all": [
					{"entity": "Release", "attribute": "review", "equals": "APPROVE"},
					{"different_companies": ["Release.report", "Release.findings"]},
					{"different_companies": ["Release.report", "Release.review"]},
					{"different_agents": ["Release.mode", "Release.report"]},
					{"any": [
						{"entity": "Release", "attribute": "sitesValidated", "gte": 3},
						{"entity": "Release", "attribute": "mode", "equals": "shadow"}
					]},
					{"not": {"entity": "Release", "attribute": "released", "equals": "yes"}}
				]
			}
		}
	],
	"lease_rules": [
		{
			"name": "releaseModel",
			"intent": "release_model",
			"roles": ["developer"],
			"predicate": "mayBeReleased",
			"template": {"ttl_seconds": 60, "single_use": true, "max_uses": 1, "requires_consensus": false},
			"priority": 100
		}
	]
}
