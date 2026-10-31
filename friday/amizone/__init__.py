"""Amizone (Phase 27): read-only sync of attendance, marks, courses, timetable, assignments and notices.

Nothing in this package ever submits anything on Amizone (the feedback and quiz routines keep their own rules).
The login uses the username and password in the vault (amizone_username / amizone_password, set with
`python -m friday.amizone.setup`); Cloudflare / CAPTCHA / OTP screens are handed to the user.
"""
