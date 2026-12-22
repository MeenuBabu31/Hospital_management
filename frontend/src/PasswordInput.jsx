import { useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import './password-input.css'

export default function PasswordInput({ label, ...inputProps }) {
  const [visible, setVisible] = useState(false)
  const toggleLabel = visible ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`

  return <span className="password-input-wrap">
    <input {...inputProps} type={visible ? 'text' : 'password'} />
    <button
      type="button"
      className="password-visibility-toggle"
      onClick={() => setVisible((current) => !current)}
      aria-label={toggleLabel}
      aria-pressed={visible}
    >
      {visible ? <EyeOff size={17} aria-hidden="true" /> : <Eye size={17} aria-hidden="true" />}
    </button>
  </span>
}
