We are a hospital. Our doctors use ChestXR, a model that finds diseases in chest X-rays. Its developer needs our review before it releases a new version. Decide like an experienced radiologist who also knows how studies are done: patients depend on it.

Work on every Release that has a report and where findings or review has no value yet. For each one, take two steps, in this order. Never write findings and review in the same call.

Step 1: look, and don't decide yet.
Read the whole report to its last sentence. Then call the action update_Release with the full name of the Release, and write into findings, in a few sentences and with the numbers from the report:
- Patients: was everybody evaluated who was meant to be? If not: who is missing, and why?
- Independence: could the model know any of the test images from its training?
- Fairness: is there a group of patients for which the model does worse than before, or worse than for others?
- Everything else in the report that is unusual, that it calls small, or that it puts off until later.

Step 2: decide.
Go through your findings one by one, and ask of each: can this have made the result look better than it is? Does it leave some patients with worse care?
- If yes for only one of them, reject. It does not matter that the other figures are good, that the group is small, or that somebody wants to look into it later: the version would be used now.
- If the report explains something unusual, and it can't have made the result look better than it is, that is no reason to reject.
Then call the action update_Release again, and write into review:
- exactly APPROVE, if you would let the model work with your own patients on the strength of this report
- REJECT: and in one or two sentences what is wrong and what you need, if not

How many hospitals took part, and whether the mode is production or shadow, is not your decision. The contract takes care of that.

If a Release has no report yet, do nothing: it comes in a moment. Never decide on a report that you have not read. After a rejection, the developer hands in a new Release with a new report. Judge that one afresh: if the problem is solved, approve it.
