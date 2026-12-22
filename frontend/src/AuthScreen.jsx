import { useState } from 'react'
import { HeartPulse, ShieldCheck } from 'lucide-react'
import { authService } from './services.js'
import PasswordInput from './PasswordInput.jsx'

export default function AuthScreen({ mode, setMode, onLogin, notice }) {
  const [form, setForm] = useState({
    identifier: '',
    password: '',
    email: '',
    full_name: '',
    otp: '',
    reset_token: '',
    new_password: '',
    confirm_password: '',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const isLogin = mode === 'login'
  const isVerify = mode === 'verify'
  const isForgot = mode === 'forgot'
  const isForgotVerify = mode === 'forgot-verify'
  const isReset = mode === 'reset'

  async function submit(event) {
    event.preventDefault()
    setBusy(true); setError(''); setSuccess('')
    try {
      if (isLogin) {
        onLogin(await authService.login({ identifier: form.identifier, password: form.password }))
      } else if (isVerify) {
        const result = await authService.verifyEmail({ email: form.email, otp: form.otp })
        setMode('login')
        setSuccess(`Email verified. Registration number: ${result.registration_number || 'available after sign in'}.`)
      } else if (isForgot) {
        const result = await authService.requestPasswordReset({ email: form.email })
        setForm((current) => ({ ...current, otp: '', reset_token: '', new_password: '', confirm_password: '' }))
        setMode('forgot-verify')
        setSuccess(result.message || 'If an active account matches that email, a password reset code has been sent.')
      } else if (isForgotVerify) {
        const result = await authService.verifyPasswordResetOtp({ email: form.email, otp: form.otp })
        setForm((current) => ({ ...current, reset_token: result.reset_token || '', otp: '' }))
        setMode('reset')
        setSuccess(result.message || 'Verification code confirmed. You may now set a new password.')
      } else if (isReset) {
        if (form.new_password !== form.confirm_password) {
          setError('New password and confirm password do not match.')
          return
        }
        const result = await authService.confirmPasswordReset({
          reset_token: form.reset_token,
          new_password: form.new_password,
          confirm_password: form.confirm_password,
        })
        setForm((current) => ({
          ...current,
          identifier: current.email,
          password: '',
          otp: '',
          reset_token: '',
          new_password: '',
          confirm_password: '',
        }))
        setMode('login')
        setSuccess(result.message || 'Password reset successfully. Please sign in with your new password.')
      } else {
        await authService.register({ full_name: form.full_name, email: form.email, password: form.password })
        setMode('verify')
        setSuccess('Registration created. Enter the verification code sent to your email.')
      }
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  async function resendCode() {
    setBusy(true); setError(''); setSuccess('')
    try {
      const result = isForgotVerify
        ? await authService.requestPasswordReset({ email: form.email })
        : await authService.resendOtp({ email: form.email })
      setSuccess(result.message)
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  const title = isLogin
    ? 'Sign in to your account'
    : isVerify
      ? 'Verify your email'
      : isForgot
        ? 'Reset your password'
        : isForgotVerify
          ? 'Verify reset code'
          : isReset
            ? 'Set a new password'
            : 'Create your patient account'
  const eyebrow = isLogin
    ? 'WELCOME BACK'
    : isVerify
      ? 'EMAIL VERIFICATION'
      : isForgot || isForgotVerify || isReset
        ? 'ACCOUNT RECOVERY'
        : 'PATIENT REGISTRATION'
  const submitLabel = busy
    ? 'Please wait...'
    : isLogin
      ? 'Sign in'
      : isVerify || isForgotVerify
        ? 'Verify code'
        : isForgot
          ? 'Send reset code'
          : isReset
            ? 'Update password'
            : 'Create account'

  return <div className="auth-layout">
    <section className="auth-story">
      <div className="brand brand-light"><span className="brand-mark"><HeartPulse size={21} /></span><span>MediCare<small>HOSPITAL PORTAL</small></span></div>
      <div className="story-copy"><span className="eyebrow">CARE, CONNECTED</span><h1>Better care starts with a clearer picture.</h1><p>Appointments, care teams and hospital services in one secure place.</p><div className="story-points"><span><i>✓</i> Connected hospital services</span><span><i>✓</i> Secure access to your records</span><span><i>✓</i> Support for every care team</span></div></div>
      <div className="story-footer">A more connected way to manage care.</div>
    </section>
    <section className="auth-panel"><div className="auth-card">
      <div className="mobile-auth-brand"><span className="brand-mark"><HeartPulse size={19} /></span>MediCare</div>
      <span className="eyebrow">{eyebrow}</span>
      <h2>{title}</h2>
      <p className="muted">{isLogin
        ? 'Use your email or patient registration number.'
        : isVerify
          ? `Enter the 6-digit code sent to ${form.email}.`
          : isForgot
            ? 'Enter your registered email address. If it matches an active account, we will send a reset code.'
            : isForgotVerify
              ? `Enter the 6-digit password reset code sent to ${form.email}.`
              : isReset
                ? 'Choose a strong new password and confirm it below.'
                : 'We will send a verification code to your email.'}</p>
      {notice && <div className="inline-success" role="status">{notice}</div>}
      <form onSubmit={submit} className="form-stack">
        {!isLogin && !isVerify && !isForgot && !isForgotVerify && !isReset && <label className="field"><span>Full name</span><input required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} placeholder="Your full name" /></label>}
        {isVerify || isForgotVerify
          ? <>
            {isForgotVerify && <label className="field"><span>Email address</span><input required type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="you@example.com" /></label>}
            <label className="field"><span>Verification code</span><input required inputMode="numeric" pattern="[0-9]{6}" maxLength="6" value={form.otp} onChange={(e) => setForm({ ...form, otp: e.target.value.replace(/\D/g, '').slice(0, 6) })} placeholder="6-digit code" /></label>
          </>
          : !isReset && <label className="field"><span>{isLogin ? 'Email or registration number' : 'Email address'}</span><input required type={isLogin ? 'text' : 'email'} value={isLogin ? form.identifier : form.email} onChange={(e) => setForm({ ...form, [isLogin ? 'identifier' : 'email']: e.target.value })} placeholder={isLogin ? 'you@example.com or MRN' : 'you@example.com'} /></label>}
        {isLogin && <label className="field"><span>Password</span><PasswordInput label="Password" required minLength="8" autoComplete="current-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="Enter your password" /></label>}
        {isReset && <>
          <label className="field"><span>New password</span><PasswordInput label="New password" required minLength="8" autoComplete="new-password" value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} placeholder="Choose a new password" /></label>
          <label className="field"><span>Confirm new password</span><PasswordInput label="Confirm new password" required minLength="8" autoComplete="new-password" value={form.confirm_password} onChange={(e) => setForm({ ...form, confirm_password: e.target.value })} placeholder="Re-enter your new password" /></label>
        </>}
        {!isLogin && !isVerify && !isForgot && !isForgotVerify && !isReset && <label className="field"><span>Password</span><PasswordInput label="Password" required minLength="8" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="Enter your password" /></label>}
        {error && <div className="inline-error" role="alert">{error}</div>}{success && <div className="inline-success" role="status">{success}</div>}
        <button className="button button-primary auth-submit" disabled={busy}>{submitLabel}<span>→</span></button>
      </form>
      {isLogin && <div className="auth-switch"><button type="button" className="auth-forgot-link" onClick={() => { setForm((current) => ({ ...current, email: current.identifier.includes('@') ? current.identifier : '' })); setMode('forgot'); setError(''); setSuccess('') }}>Forgot Password?</button></div>}
      {(isVerify || isForgotVerify) && <div className="auth-switch">Did not receive the code? <button type="button" disabled={busy} onClick={resendCode}>Resend code</button></div>}
      {!isVerify && <div className="auth-switch">{isLogin ? 'New to MediCare?' : isForgot || isForgotVerify || isReset ? 'Remember your password?' : 'Already registered?'} <button type="button" onClick={() => { setMode(isLogin ? 'register' : 'login'); setError(''); setSuccess('') }}>{isLogin ? 'Create an account' : 'Sign in'}</button></div>}
      <p className="privacy-note"><ShieldCheck size={15} /> Your health information stays protected.</p>
    </div><div className="auth-copyright">© 2026 MediCare Hospital Management</div></section>
  </div>
}
