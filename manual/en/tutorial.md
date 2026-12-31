# Follow along with Colvia

[User guide](README.md) · [한국어](../ko/tutorial.md) · English

Install Colvia, connect a folder, and try writing a customer inquiry report or building a team to-do web app. In either exercise, you’ll agree on the scope, review a submission and its checks, and find the same task in a new chat.

[Install and connect](#install-and-connect) · [Customer inquiry report](#customer-inquiry-report) · [Team to-do web app](#team-to-do-web-app) · [What to try next](#what-to-try-next)

## What you’ll use

| Part | What it does |
| --- | --- |
| You | Explain the goal, approve which files are in scope and how to check the result, then decide whether to accept the submission or ask for changes. |
| Codex or Claude Code | Reads your project material and rules, proposes a plan, edits files, runs checks, and submits the result through Colvia. |
| The project folder and Colvia | The folder holds your documents and code. The Colvia launcher helps the connected agent find its Work records. Colvia keeps approvals, submitted contents, and acceptance records in your device’s user data directory. |

Colvia calls each assignment a Work. Granting access to a file or permission to run a command in your app or CLI does not approve the plan. Review the scope before you approve it, then decide whether to accept the result after you read the submission.

## Install and connect

1. On macOS with Apple Silicon or Windows 11 on x64 or ARM64, open Codex or Claude Code and confirm you’re signed in. See the [platform and agent access requirements](reference.md#environments) for your setup.
2. On Mac, open Terminal. On Windows, open PowerShell from the Start menu without administrator privileges. Follow the [installation guide](install.md#install) to run the official command for your system. Check the installed version when setup finishes.
3. Create a local practice folder and open it in Codex or Claude Code. You can also connect an existing project. To connect a Git repository, open its top-level folder. It contains a hidden `.git` entry and usually has the repository’s name. Ask:

   > Connect this folder to Colvia.

   If no preview appears, see [Set up chat or connect without a skill](install.md#chat-setup).

4. On Mac and Windows, the agent first suggests ordinary Work for new edits. You can start without Git. To edit a separate copy on Windows, ask for protected Git Work. If you want a new repository, check the folder and initial branch before approving initialization. If asked to [register Git](git.md#git-register), check which executable Colvia will use.

   In the connection preview, check which files will be added and where records will go. If a first commit is needed, review the files, exclude secrets and large temporary files, and approve the commit separately. To defer Git, say “Just connect the folder.” You can start protected Git Work once Git is ready. [Check access](install.md#access)

   **Check where edits will happen.** In ordinary Work, your agent edits project files directly, even before acceptance. Stopping submission or deferring acceptance does not undo those edits. In protected Git Work on Windows, Colvia runs the agent in a separate copy. After accepting a revision, check that the changes reached your project. [If preparation stops](work.md#protected-tool-preparation)
5. In the current chat, tell the agent what you want to do in a sentence or two. If you’ve already shared a goal, the agent can use it and your project rules to propose a plan. In an empty folder, you could start with “I’d like to make a team to-do app.”

On a new installation, Colvia sets up automatic notifications at the first connection. Allow notifications on your device to hear when a revision is ready. You can keep working if you decline. Updates preserve your setting. To turn them off, say “Turn off Colvia notifications.”

Stepping away before the first submission? Ask the agent to save your progress. In a new chat in the same folder, say “Pick up where we left off” to see the latest note and which files have changed since. [Using progress notes](work.md#progress-note)

Pick either exercise to start. If you try both, install Colvia once and connect a new folder for each exercise.

## Customer inquiry report

### Prepare the example files

Save these fictional customer inquiries as a UTF-8 file named `inquiries.csv` in the practice folder. Create `report.md` with the heading `# Weekly customer inquiry report`.

~~~csv
id,type,inquiry
Q01,Refund,When will the card reversal appear?
Q02,Refund,Where can I request a refund?
Q03,Refund,My cancellation was confirmed but the charge is still there.
Q04,Refund,Can I get a refund on an order placed with a coupon?
Q05,Refund,How can I check whether you received my refund request?
Q06,Shipping,My order has been preparing to ship for two days.
Q07,Shipping,When will I get another update about the delay?
Q08,Shipping,My tracking number still shows no results.
Q09,Shipping,The delivery estimate has passed. When will my order arrive?
Q10,Usage,How do I use my reward points?
Q11,Usage,Where can I find the receipt in my order history?
Q12,Other,What are your customer service hours?
~~~

**For protected Git Work on Windows**, save both files first, then check whether they’re ready.

> Have both inquiries.csv and report.md been committed to Git? Can we start protected Work?

If either file has not been committed, review its contents and the list of files to include before approving the commit. If you’re using an existing repository, check the [Git guide](git.md).

### Approve the scope and review the result

1. In the connected folder, ask:

   > Turn these 12 inquiries into a one-page report for our weekly operations meeting. Include the count for each category, recurring questions, and two ways we could improve our guidance. We’ll decide priorities at the meeting.

   Check that the agent proposes reading `inquiries.csv` and editing only `report.md`. Review the file scope and the checks, then approve the plan if it looks right.

   > Go ahead with that scope. Keep the source inquiries intact and edit only report.md.

2. When the report is submitted for review, check the changed files and test results. Expect 5 refund, 4 shipping, 2 usage, and 1 other inquiry, for a total of 12.
3. Open a new chat in the same project and ask the question below. If several Works have similar titles, select this report.

   > Show me what I need to review in the weekly inquiry report. Which files changed, and what decision do you need from me?

4. Read the result and request a change within the approved scope.

   > Suggest giving customers a time for the next update if a delivery is still late. Change only the report.

   Ask “Show me just the sentences that changed in the new submission.” If Colvia tells you the revision cannot be resubmitted, keep the earlier submission and ask for a new plan.

5. If the revision is ready, say “I accept this revision.” Check that `report.md` matches it and `inquiries.csv` is unchanged. To practice resuming a review the next day, leave the submission open and skip to the next section before accepting.

If submission stops, ask “Did my files change? Is there a revision to review?” Ordinary Work leaves edits in your folder. Protected Git Work applies changes only after acceptance. [Check the submission status](work.md#review)

<a id="the-next-day-pick-up-from-a-change-request"></a>
<a id="review-in-another-chat"></a>

### Check a revision and its reason in a new chat

Try this before accepting the report. If you’ve already accepted it, [compare the accepted revision with the current file](work.md#resume).

> Give refunds their own table because a different team handles them. Include that reason in the change request.

After the agent submits the revision, open the same folder in a new chat on the same device and user account. In Claude Desktop, use a local session in the Code tab. A cloud task or another worktree may not have the connection. Check the command and records folder if the new tool requests access.

> What did I ask you to change in the weekly inquiry report, and why? Show me the revision that’s ready for review.

Check that the five refund inquiries have their own table and that the remaining seven bring the total to twelve. Does the change request say that another team handles refunds? If the reason is missing, tell the agent what it was. Accept the revision once you’re satisfied.

## Team to-do web app

### Decide what goes into the first version

Connect a separate empty folder and describe what you want to do.

> After meetings, our action items get scattered across chats. I’d like a small web app where our four operations team members can see who owns each task and whether it’s done.

If the agent asks where you’ll run it and how you’ll check it, try:

> One shared list is enough for the first version. Use fictional data. I’ll check it in two browser tabs on this laptop. Save account sign-in for later.

The agent might propose a small Node.js server and a browser page. If you choose Node.js, check the environment with `node --version` and `npm --version`. Ask the agent to record the run and test commands and the browser address in the project README.

Here’s how the conversation might go just before you approve the first version.

> **You** “I want to add tasks, assign someone to each one, and mark tasks complete. When I reopen the app, I should still see the list, the assignees, and which tasks are complete.”
>
> **Agent** “I’ve listed the files for the page, server, list storage, and tests in the plan. I’ll add a task in one tab, then assign it to someone and mark it complete in the other. I’ll check that both tabs show the same list, assignees, and completion status after a refresh and again after a server restart.”

If the files and checks in the plan match the first version you want, approve them together by saying, “Go ahead with that scope.”

Suppose the task disappears after a server restart. If the storage code is in the approved scope, the agent can fix it and repeat the check without waiting for you to say “keep going.” Respond separately if Codex or Claude Code asks for permission to run a command.

If the fix also requires a configuration file outside the plan, first ask why and how the agent will verify the change. Review and approve the additional scope for ordinary Work, or request a new plan for protected Git Work. Keep the original criteria even if a check fails.

### Run the app and review the result

Start with the submitted files and the results of each planned check. If any checks failed or could not run, ask what happened and what the agent fixed. When you can run the app depends on how the agent worked.

| Workflow | Before running the app |
| --- | --- |
| Ordinary Work | The agent has already written the app to the project folder. You can try it before accepting. |
| Protected Git Work on Windows | The new app files are still in the separate copy. Review the submission and checks first. Request changes if needed. When you’re satisfied, say “I accept this first version.” Confirm that the files have been applied to the project. |

Once the app files are in your project, try these steps.

1. Run the app using the commands in its README. Open the same address in two browser tabs. In the first tab, add “Draft refund guidance” and “Update shipping delay policy.”
2. Refresh the second tab. Check that both items appear. Assign one item to someone and mark it complete. Refresh the first tab and check that it shows the same assignee and completion status.
3. Restart the server. Check that both items, the assignee and the completion status are still there.

**If the submission is still open**, accept it when it works as expected or request changes. **If you’ve already accepted**, request a new Work for any changes. Save ideas such as hiding completed tasks as [follow-up candidates](work.md#follow-up).

Open a new chat in the same project and ask “Show me the accepted revision of the to-do app, its check results and what’s left to do.”

## What to try next

- **Check the report notification.** With automatic notifications enabled, you don’t need to ask. In request-only mode, say “Notify me when the report is ready” before submission. If a notification is missing, ask “Is anything waiting for my review?” before submitting again. [Settings and delivery](maintenance.md#notifications)
- **Pick up with another agent.** If you use both Codex and Claude Code, open the same project with the other agent and find the Work. That agent needs access to the project folder and the Colvia records.
- **Put an accepted result into Git.** If your project uses Git, review the changes to commit and the current staging area, then approve the integration separately. [Git integration guide](git.md#git-integration)
- **Back up the records.** Back up your project files and Colvia records separately. [Back up and restore records](records.md#backup)
- **Find help for your next step.** [Set up notifications](maintenance.md#notifications) · [Updates and recovery](maintenance.md#update) · [Continue after a folder move](records.md#move) · [Disconnect a project](maintenance.md#disconnect)

### When demonstrating the exercises

Use fictional data and say when you’re showing a submission or app screen prepared in advance. For a walkthrough from scratch, show installation, connection, scope approval, check results, lookup in a new chat, and acceptance.
