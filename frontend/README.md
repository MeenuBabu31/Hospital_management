# MediCare frontend

React + Vite frontend for the Django REST Framework API. The app uses the existing JWT login and reads the current user's live permission list from `/api/v1/auth/me/`; Django remains responsible for authorization and object-level access.

## Run locally

1. Start the Django backend and PostgreSQL database using the existing backend setup.
2. Copy `.env.example` to `.env` if the API is not at `http://127.0.0.1:8000/api/v1`.
3. Run `npm install`, then `npm run dev` from this directory.

## Implemented API-connected screens

- Sign in, patient registration, session restore, token refresh, and sign out.
- Role-based workspaces for patients, doctors, administrators, and staff.
- Patient department and doctor directory, slot lookup, appointment booking, cancellation, and appointment history.
- Patient profile updates and prescriptions; doctor appointments, weekly schedule, and leave requests.
- Staff task status updates and profile access.
- Admin department and patient listings, appointment views, daily reports, PDF/Excel downloads, notifications, and permission catalogue.
- Pharmacy dashboard, medicine stock, and alert summaries for accounts granted pharmacy permissions.

The current Django project does not expose a chatbot endpoint, doctor/staff creation UI, or RBAC grant/revoke UI. Those workflows are not simulated in the frontend.
