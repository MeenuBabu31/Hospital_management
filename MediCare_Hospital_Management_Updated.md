Hospital Management System with Intelligent Appointment Booking

 

Introduction

Hospital Management System designed to organize and simplify common hospital operations through a centralized digital platform. The system supports the management of patients, doctors, departments, appointments, prescriptions and hospital reports.

Patients can communicate with the chatbot using natural language to ask hospital-related questions, find departments and doctors, check appointment availability, and request appointment bookings. The chatbot is designed to connect with the hospital's authorized backend services so that appointment actions are validated before they are saved.

Aim and Objectives

**Aim**

To develop a secure, user-friendly hospital management platform that centralizes hospital operations and provides an AI chatbot for hospital information and appointment assistance.

**Objectives**

Provide secure authentication and a centralized Hybrid Role-Based Access Control (RBAC) system for administrators, doctors, patients and staff. Developers define the available permissions, while authorized administrators assign or revoke those predefined permissions.

Maintain organized records of patients, doctors and hospital departments.

Allow patients to search for doctors and request appointments.

Check doctor availability and prevent conflicting bookings.

Allow doctors to view and manage appointments assigned to them.

Allow administrators to view hospital-wide appointments and daily doctor-wise reports.

Provide an AI chatbot for answering approved hospital information questions.

Enable authenticated patients to request appointment actions through natural conversation.

Maintain appointment history and relevant prescription records.

 

User Roles and Functional Modules

**Administrator Module**

The administrator manages the hospital and its staff. The admin can view and manage the main activities of the hospital.

* Dashboard with hospital details and summary reports.  
* Add, view, update and deactivate doctor accounts.  
* View and manage patient records based on access rights.  
* Add and manage hospital departments.  
* Assign doctors to departments.  
* View and manage all hospital staff, including nurses, lab technicians, pharmacists, receptionists, cleaning staff, security staff and maintenance workers.  
* Create and manage staff accounts and their roles.  
* Assign and revoke predefined permissions for supported roles and staff subtypes, subject to authorization rules.  
* Review permission-change audit records and prevent administrators from granting permissions beyond their own authority.  
* View and manage doctor availability.  
* View doctor leave requests, including emergency leave.  
* View all appointments and filter them by date, doctor, department or status.  
* View appointments affected by doctor leave.  
* Generate daily doctor-wise and department-wise reports.  
* Download reports in PDF and Excel formats.  
* View important activities performed in the system.

**Doctor Module**

Each doctor will have a separate login account. The doctor can manage their appointments and consulting schedule.

* Secure doctor login.  
* View a personal dashboard with daily appointment details.  
* View only appointments assigned to that doctor.  
* View patient details related to their appointments.  
* Update appointment status.  
* Create and manage patient prescriptions.  
* Set consulting days and times.  
* Set the duration of each consultation.  
* Add or change available dates and time slots.  
* Mark unavailable days and holidays.  
* Apply for normal or emergency leave.  
* View appointments affected by their leave.

When a doctor takes emergency leave, the system will update their availability and inform the admin and affected patients.

 

**Patient Module**

Patients can register and access their own hospital details through a secure account.

* Register and log in securely.  
* Get a unique Patient Registration Number after registration.  
* Log in using either the registration number or email and password.  
* View their registration number on the dashboard.  
* View and update allowed profile details.  
* Browse hospital departments and doctor profiles.  
* View available doctors, dates and consulting times.  
* Book appointments with selected doctors.  
* View upcoming and previous appointments.  
* Request appointment cancellation.  
* Reschedule appointments.  
* View prescriptions shared by doctors.  
* View their appointment notifications.  
* Receive appointment updates through email, SMS and the patient dashboard.  
* Use the AI chatbot for hospital questions and appointment help.

**Emergency Leave Notifications:**

When a doctor takes emergency leave, affected patients will receive an email and SMS. They will also see a notification after logging in.

Patients can choose either:

* Select another available doctor from the same department.  
* Reschedule with the same doctor for another available date.

The system will keep the old appointment details in the history.

**Hybrid Role-Based Access Control (RBAC) Module**

The system will use a centralized Hybrid RBAC model implemented entirely in Django.

* Developers define and maintain the approved permission catalogue in the application code. Each permission has a unique code, name and description.
* Authorized administrators can assign or revoke only permissions that already exist in the approved catalogue.
* Permissions can be assigned to the system's primary roles (Administrator, Doctor, Patient and Staff) and, where applicable, to staff subtypes such as Nurse, Pharmacist, Receptionist and Laboratory Technician.
* Existing user identity and role fields remain the source of role identity. The RBAC design will extend the existing account model rather than replace it with a second user or role system.
* Django REST Framework enforces permissions on the server for API access, object access, data querysets and business operations. Frontend route restrictions are only for user experience and are not a substitute for backend checks.
* Object-level rules ensure that doctors access only their assigned work and patients access only their own records. Staff access is limited to the information and tasks required for their assigned duties.
* Permission changes are recorded in an audit log with the administrator, action, affected role or staff subtype, permission and timestamp.
* The system prevents unauthorized permission changes, self-granting of privileges and privilege escalation.
* Permission updates should take effect without relying on stale permission claims stored in long-lived authentication tokens.

The permission catalogue and its assignments will be managed through Django models, services, API endpoints and administrative interfaces. The exact permission list will be finalized against the features and access rules of each module.

**Staff Module**

The hospital has different types of staff apart from doctors. The admin can manage all staff accounts.

* Secure staff login.  
* View their own dashboard.  
* View their assigned work.  
* View and update allowed personal details.  
* Manage their assigned tasks based on their role.

Staff roles include:
* Nurses  
* Laboratory technicians  
* Pharmacists  
* Receptionists  
* Cleaning staff  
* Maintenance staff  
* Security staff  
* Other hospital workers

Each staff member will have access only to the features needed for their work.

 **Pharmacy Management Module**

* Manage medicine details and categories.  
* Add, update and view medicine stock.  
* Track available quantities.  
* Monitor expiry dates.  
* Record medicine purchases and stock updates.  
* Manage prescriptions received from doctors.  
* Record medicines dispensed to patients.  
* Generate low-stock and expiry alerts.  
* Allow the pharmacist to access the pharmacy dashboard.

 

**AI Chatbot Module**

An  AI chatbot powered by the Google Gemini API. It will provide two services: a Hospital Information Assistant and an Appointment Assistant.

**1\.** 	**Hospital Information Assistant (Public Chatbot)**

This chatbot will be available to everyone, even without login.

* Answer common questions about the hospital.  
* Provide details about hospital facilities and services.  
* Show department information.  
* Provide doctor names and specializations.  
* Answer questions about hospital timings.  
* Explain patient registration and appointment procedures.  
* Retrieve answers from approved hospital documents and FAQs.

**2\.** 	**Appointment Assistant (Patient Chatbot)**

This assistant will be available only to logged-in patients.Understand appointment requests in simple language. Identify the patient through their logged-in account.Ask for the required details, such as department, doctor and date.

* Show available doctors and consulting times.  
* Help patients select an available appointment slot.  
* Ask for confirmation before booking.  
* Display the appointment reference number.  
* Help patients view their appointments.  
* Help patients cancel or reschedule appointments.  
* Guide patients when their doctor takes emergency leave.  
* Allow patients to choose another doctor or reschedule with the same doctor.

The chatbot will use the patient's login details to identify them. It will not depend on a patient number typed into the chat.

The chatbot will use Gemini to understand and answer questions. Django will check doctor availability and perform actual appointment bookings. The chatbot will not give medical diagnoses or prescribe medicines.

Technology Stack

**React.js**: Builds the user interface, dashboards and interactive pages.

**Django:** Manages all backend application logic, authentication, Hybrid RBAC, hospital workflows, business rules, AI integration, RAG orchestration and data operations.

**Django REST Framework:** Provides secure REST APIs for the React frontend and enforces authentication, role permissions and object-level access on the backend.

**PostgreSQL**: Stores structured data such as patients, doctors, departments, appointments, prescriptions and pharmacy records**.**

**LLM (Large Language Model):** Google Gemini understands natural-language messages and generates conversational responses.

**Gemini API:** Connects the Django backend with Google's Gemini model using a securely stored API key.

**RAG (Retrieval-Augmented Generation):** Implemented within Django to retrieve relevant information from hospital documents and FAQs for accurate chatbot responses.

**pgvector:** Stores and searches document embeddings in PostgreSQL for similarity-based retrieval**.**

**Gmail SMTP: Sends email OTPs for verification and appointment-related notifications.**

**JWT Authentication:** Provides secure token-based authentication. Django performs current permission checks on protected requests so permission changes are not dependent on outdated token claims.  

**Hybrid RBAC:** Uses a developer-maintained permission catalogue and database-backed assignments managed by authorized administrators. 
 Security and Privacy

System handles personal and potentially sensitive health-related information. Security and privacy must therefore be considered throughout the design and implementation.

·       Use Django's secure password hashing and established authentication practices.  
·       Enforce role-based permissions on the server for every protected operation.  
·       Ensure doctors can access only appointments and patient information required for their assigned work.  
·       Ensure patients can access only their own profile, appointments and permitted records.  
·       Use HTTPS in deployed environments.  
·       Validate and sanitize incoming data.  
·       Protect API credentials and secret keys using environment variables.  
·       Avoid placing sensitive patient details in application logs or unnecessary chatbot prompts.  
·       Apply a defined retention policy to chat history and audit logs.  
·       Use database backups and access controls.  
   
Conclusion

System is proposed as an integrated Hospital Management System that combines essential hospital operations with an AI-powered conversational assistant. The system supports administrators in managing hospital information and reviewing daily reports, helps doctors manage their assigned appointments, and allows patients to access services and request appointments.

By using React, Django and PostgreSQL, the project provides a React-based user interface and a centralized Django backend for hospital operations, authentication, Hybrid RBAC and AI functionality. Gemini is integrated through Django, while the chatbot relies on Django's backend validation for secure and accurate hospital information and appointment services.

The proposed system provides a foundation that can be developed further with additional healthcare workflows and integrations.

 

