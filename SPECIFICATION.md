# Kudos System Specification

**Project:** Kudos feature for the internal employee portal
**Author / Architect:** Ankit Tyagi
**Status:** Approved
**Repository:** (add public repository link here after pushing)

## 1. Source Request

> Create a feature for our internal web app that allows users to give 'kudos' to their colleagues. A user should be able to select another user from a list, write a short message of appreciation, and submit it. There should also be a public feed on the main dashboard where all recently submitted kudos are visible.

## 2. Architect Additions

The AI-generated draft did not cover the items below. They were added during review.

- Content moderation: an administrator can hide, unhide or delete inappropriate kudos.
- Abuse controls: spam limits, duplicate detection, and no kudos to yourself.
- Moderation audit fields in the database: who moderated, when and why.
- Input sanitisation, so a message can never run as code in another person's browser.

## 3. Functional Requirements

### 3.1 User Stories

| ID | As a... | I want to... | So that... |
|----|---------|--------------|------------|
| US-1 | user | sign in with my email and password | only employees can use the portal |
| US-2 | user | choose a colleague from a dropdown list | I give kudos to the right person |
| US-3 | user | write a short message of appreciation (max 500 characters) | I can say thanks in my own words |
| US-4 | user | submit the kudos | it is saved and shown to everyone |
| US-5 | user | see a feed of recent kudos on the dashboard | I can see appreciation across the company |
| US-6 | user | get a clear error message if something is wrong | I know how to fix my submission |
| US-7 | administrator | hide an inappropriate kudos | it disappears from the public feed but is kept for review |
| US-8 | administrator | delete a kudos that breaks the rules | it is removed from view permanently |
| US-9 | administrator | record a reason when I moderate | there is an audit trail |
| US-10 | administrator | see hidden and deleted kudos in a moderation view | I can review or restore them |

### 3.2 Acceptance Criteria

**US-1 Authentication**
- A user can sign in with a valid email and password.
- A wrong password shows "Invalid email or password" and does not reveal which part was wrong.
- Pages other than the sign-in page redirect to sign in when the user is not signed in.

**US-2 Select a colleague**
- The list shows all active users except the signed-in user, sorted by name.
- A user cannot give kudos to themselves.

**US-3 and US-4 Create kudos**
- The message must have 1 to 500 characters after trimming spaces.
- An empty or too-long message is rejected with a clear error.
- A recipient is required and must be an existing, active user.
- On success the kudos is saved and the user sees a confirmation.

**US-5 Public feed**
- The dashboard shows the newest kudos first, 20 per page, with a "Load more" option.
- Each item shows sender name, recipient name, message and time.
- Only visible kudos are shown (is_visible is true and not deleted).

**US-6 Errors**
- Every error shows a plain-language message. Nothing shows a stack trace to the user.

**US-7 Hide**
- An administrator can hide a kudos. It disappears from the feed for everyone immediately.
- Hidden kudos stay in the database and can be unhidden.

**US-8 Delete**
- An administrator can delete a kudos. It is a soft delete (is_deleted is true) so the audit trail remains.
- A deleted kudos never appears in the public feed.

**US-9 Reason and audit**
- Hide and delete each require a reason (1 to 200 characters).
- The system stores who moderated, when, and the reason.

**US-10 Moderation view**
- Only administrators can open it. It lists all kudos with their status and has filters for visible, hidden and deleted.
- Normal users who try to open it get "403 Forbidden".

### 3.3 Edge Cases and Abuse Rules

| Case | Rule |
|------|------|
| Spam | A user can send at most 5 kudos per hour. The 6th is rejected with a "try again later" message. |
| Duplicate submission | The same sender, recipient and message within 60 seconds is rejected as a duplicate (this also stops double-clicks). |
| Kudos to self | Rejected. |
| Inappropriate content | Admins hide or delete after the fact. A small blocked-word list rejects obvious abuse at submit time. |
| HTML or script in a message | Stored as plain text and always escaped when displayed. |
| Recipient deactivated later | Old kudos stay visible. The user no longer appears in the dropdown. |
| Very long or empty message | Rejected by validation (1 to 500 characters). |
| Admin moderates their own kudos | Allowed, and still logged. |

## 4. Technical Design

### 4.1 Technology

- Backend: Python 3 with Flask.
- Database: SQLite (file based, no extra server needed).
- Frontend: server-rendered HTML pages with a little JavaScript for "Load more" and form messages. No build step.
- Tests: Python unittest.

### 4.2 Database Schema

**users**

| Field | Type | Notes |
|-------|------|-------|
| id | INTEGER | Primary key |
| name | TEXT | Required |
| email | TEXT | Required, unique |
| password_hash | TEXT | Hashed, never plain text |
| role | TEXT | "user" or "admin", default "user" |
| is_active | BOOLEAN | Default true |
| created_at | TIMESTAMP | Default now |

**kudos**

| Field | Type | Notes |
|-------|------|-------|
| id | INTEGER | Primary key |
| sender_id | INTEGER | Foreign key to users.id, required |
| recipient_id | INTEGER | Foreign key to users.id, required |
| message | TEXT | Required, 1 to 500 characters |
| created_at | TIMESTAMP | Default now |
| is_visible | BOOLEAN | Default true. Set false to hide (added for moderation) |
| is_deleted | BOOLEAN | Default false. Soft delete (added for moderation) |
| moderated_by | INTEGER | Foreign key to users.id, null until moderated |
| moderated_at | TIMESTAMP | Null until moderated |
| moderation_reason | TEXT | Null until moderated, max 200 characters |

**Indexes:** kudos(created_at DESC) for the feed, kudos(sender_id, created_at) for the spam limit.

**Relationships:** one user has many kudos as sender and many kudos as recipient. A kudos has at most one moderator.

### 4.3 API Endpoints

| Method | Path | Who | Purpose | Success | Errors |
|--------|------|-----|---------|---------|--------|
| POST | /api/login | anyone | Sign in with email and password | 200 | 401 |
| POST | /api/logout | signed in | Sign out | 200 | 401 |
| GET | /api/users | signed in | List active colleagues for the dropdown | 200 | 401 |
| GET | /api/kudos?page=1 | signed in | Public feed, visible kudos only, 20 per page | 200 | 401 |
| POST | /api/kudos | signed in | Create kudos with recipient_id and message | 201 | 400, 401, 429 |
| GET | /api/admin/kudos?status=all | admin | Moderation list with filters | 200 | 401, 403 |
| POST | /api/admin/kudos/{id}/hide | admin | Hide a kudos, reason required | 200 | 400, 403, 404 |
| POST | /api/admin/kudos/{id}/unhide | admin | Make a hidden kudos visible again | 200 | 403, 404 |
| POST | /api/admin/kudos/{id}/delete | admin | Soft delete, reason required | 200 | 400, 403, 404 |

Errors return JSON in the form {"error": "plain message"}. Code 429 means too many requests (spam limit).

### 4.4 Frontend Pages and Components

- **Sign-in page:** email and password form.
- **Dashboard (main page):** contains the Give Kudos form and the Kudos Feed.
  - Give Kudos form: recipient dropdown, message box with a live character counter, submit button.
  - Kudos Feed: list of cards, newest first, with a "Load more" button.
- **Moderation page (admin only):** table of kudos with a status filter and Hide, Unhide and Delete buttons that ask for a reason.
- The layout is responsive, so it works on a phone and a desktop.

### 4.5 Security

- Passwords are stored as hashes, never in plain text.
- Sessions use a signed cookie. Admin routes check the role on the server for every request.
- All database queries use parameters, to prevent SQL injection.
- All user text is escaped when displayed, to prevent script injection.
- Moderation actions need an admin role, even if a normal user knows the URL.

### 4.6 Performance

- Feed is paginated (20 per page) and uses an index on created_at.
- The spam limit check uses the sender and created_at index.

### 4.7 Error Handling and Logging

- Validation errors return 400 with a clear message.
- Unexpected errors return 500 with a generic message and are written to a log file with the details.
- Every moderation action is logged with who, what, when and why.

## 5. Implementation Plan

| Step | Task | Depends on |
|------|------|------------|
| 1 | Project setup, folder layout, requirements file | none |
| 2 | Database schema and seed data (sample users, one admin) | 1 |
| 3 | Sign-in, sign-out and role checks | 2 |
| 4 | Users and kudos feed endpoints | 3 |
| 5 | Create kudos with validation, spam and duplicate rules | 4 |
| 6 | Admin moderation endpoints (hide, unhide, delete with reasons) | 5 |
| 7 | Frontend pages (sign in, dashboard, moderation) | 4, 5, 6 |
| 8 | Automated tests for all rules above | 5, 6 |
| 9 | README with run instructions, and final review | 7, 8 |

### 5.1 Testing Strategy

- Unit tests for validation, the spam limit, duplicate detection and self-kudos.
- Tests that normal users cannot reach admin endpoints (403).
- Tests that hidden and deleted kudos never appear in the feed.
- Tests that HTML in a message is escaped.

### 5.2 Deployment Considerations

- Runs locally with one command (python app.py).
- For production: use a production web server, set a secret key through an environment variable, and move from SQLite to a hosted database if there are many users.
- Back up the database file regularly.
