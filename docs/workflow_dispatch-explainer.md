# workflow_dispatch — a quick explainer

`workflow_dispatch` is a GitHub Actions trigger that lets a workflow be started manually — either from the Actions tab in the GitHub UI, from the REST API (`POST /repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches`), or from a GitHub App like Kartr. It's the right choice when you want a workflow that only runs on demand, not on every push, PR, or schedule.

Compared to `push` and `pull_request` triggers, `workflow_dispatch` gives you a one-off, human-in-the-loop shape: no code change needs to happen to fire it, and you can pass typed input parameters at dispatch time. Compared to `schedule`, it's for the ad-hoc case where you don't want a fixed cadence.

**Gotcha:** the workflow file with `workflow_dispatch` must first be merged to the repo's default branch before the "Run workflow" button shows up in the UI or the REST API accepts a dispatch. A PR-only branch with a fresh `workflow_dispatch` job can't be triggered from the API — one of the sharper corners of the trigger's UX.
