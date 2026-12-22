
import { useEffect, useState } from 'react'
import {
  HeartPulse, Menu, X, ArrowRight, CalendarDays,
  Stethoscope, Activity, Microscope, Ambulance,
  ShieldCheck, Clock, MapPin, Phone, ChevronRight
} from 'lucide-react'
import './public-home.css'
import { departmentService } from './services.js'
import { results } from './api.js'


const services = [
  { icon: Stethoscope, title: 'Expert Consultation', text: 'Consult experienced doctors across multiple specialties.' },
  { icon: Activity, title: 'Advanced Diagnostics', text: 'Modern diagnostic services for accurate healthcare.' },
  { icon: HeartPulse, title: 'Patient Care', text: 'Personalized care focused on your health and comfort.' },
  { icon: Ambulance, title: 'Emergency Care', text: 'Dedicated support for urgent medical needs.' },
  { icon: Microscope, title: 'Laboratory Services', text: 'Reliable laboratory testing and medical investigations.' },
  { icon: ShieldCheck, title: 'Safe Healthcare', text: 'Patient-focused services with privacy and security.' },
]

const gallery = [
  { title: 'Hospital Reception', image: 'https://images.unsplash.com/photo-1519494026892-80bbd2d6fd0d?w=700' },
  { title: 'Modern Patient Rooms', image: 'https://images.unsplash.com/photo-1631815588090-d4bfec5b1ccb?w=700' },
  { title: 'Medical Care', image: 'https://images.unsplash.com/photo-1551076805-e1869033e561?w=700' },
]

export default function PublicHome({ onNavigate }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const [departments, setDepartments] = useState([])
  const [activeService, setActiveService] = useState(null)

  useEffect(() => {
    departmentService.publicList().then((data) => setDepartments(results(data))).catch(() => setDepartments([]))
    const readRoute = () => {
      const match = window.location.hash.match(/^#\/services\/([^/?#]+)/)
      setActiveService(match ? decodeURIComponent(match[1]) : null)
    }
    readRoute()
    window.addEventListener('hashchange', readRoute)
    return () => window.removeEventListener('hashchange', readRoute)
  }, [])

  const openService = (department) => { window.location.hash = `/services/${encodeURIComponent(department.code.toLowerCase())}` }
  const service = departments.find((department) => department.code.toLowerCase() === activeService)

  const navigate = (page) => {
    setMenuOpen(false)
    onNavigate(page)
  }

  return (
    <div className="public-site">
      <div className="public-topbar">
        <div className="public-container topbar-inner">
          <span><Phone size={14} /> Contact hospital support</span>
          <span><Clock size={14} /> Caring for you every day</span>
        </div>
      </div>

      <header className="public-header">
        <div className="public-container nav-inner">
          <button className="public-logo" onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}>
            <span className="public-logo-icon"><HeartPulse size={25} /></span>
            <span>MediCare<small>HOSPITAL & HEALTHCARE</small></span>
          </button>

          <button className="public-menu-toggle" onClick={() => setMenuOpen(!menuOpen)}>
            {menuOpen ? <X /> : <Menu />}
          </button>

          <nav className={menuOpen ? 'public-nav open' : 'public-nav'}>
            <a href="#home" onClick={() => setMenuOpen(false)}>Home</a>
            <a href="#about" onClick={() => setMenuOpen(false)}>About</a>
            <a href="#services" onClick={() => setMenuOpen(false)}>Services</a>
            <a href="#doctors" onClick={() => navigate('doctors')}>Doctors</a>
            <a href="#gallery" onClick={() => setMenuOpen(false)}>Gallery</a>
            <button className="public-login" onClick={() => navigate('track-appointment')}>Track Appointment</button>
            <button className="public-login" onClick={() => navigate('login')}>Login</button>
            <button className="public-register" onClick={() => navigate('register')}>Register <ArrowRight size={15} /></button>
          </nav>
        </div>
      </header>

      <main>
        <section className="public-hero" id="home">
          <div className="public-container hero-inner">
            <div className="hero-content">
              <span className="public-eyebrow"><HeartPulse size={15} /> WELCOME TO MEDICARE</span>
              <h1>Your Health.<br /><span>Our Priority.</span></h1>
              <p>Compassionate care, experienced medical professionals and modern healthcare services—all in one place.</p>
              <div className="hero-buttons">
                <button className="hero-primary" onClick={() => navigate('register')}>
                  Book an Appointment <ArrowRight size={17} />
                </button>
                <a className="hero-secondary" href="#about">Discover MediCare</a>
              </div>
              <div className="hero-trust">
                <span><ShieldCheck size={17} /> Patient-focused care</span>
                <span><Clock size={17} /> Convenient appointments</span>
              </div>
            </div>
            <div className="hero-image">
              <img src="https://images.unsplash.com/photo-1586773860418-d37222d8fce3?w=1100" alt="Modern hospital building" />
              <div className="hero-image-card">
                <span className="hero-card-icon"><HeartPulse size={22} /></span>
                <div><b>Care that matters</b><small>Your health is important to us.</small></div>
              </div>
            </div>
          </div>
        </section>

        <section className="public-highlights">
          <div className="public-container highlight-grid">
            <div><Stethoscope /><b>Expert Doctors</b><small>Professional medical care</small></div>
            <div><Activity /><b>Modern Facilities</b><small>Quality healthcare services</small></div>
            <div><ShieldCheck /><b>Patient Safety</b><small>Your care comes first</small></div>
            <div><CalendarDays /><b>Easy Appointments</b><small>Convenient online booking</small></div>
          </div>
        </section>

        <section className="public-section" id="about">
          <div className="public-container about-grid">
            <div className="about-image">
              <img src="https://images.unsplash.com/photo-1576091160399-112ba8d25d1d?w=900" alt="Healthcare professionals" />
              <div className="about-image-label"><HeartPulse size={21} /> Caring for every patient</div>
            </div>
            <div className="about-content">
              <span className="public-eyebrow">ABOUT MEDICARE</span>
              <h2>Healthcare built around <span>you.</span></h2>
              <p>MediCare is designed to make healthcare more accessible and convenient. Our hospital management platform connects patients, doctors and healthcare teams through a unified system.</p>
              <p>From discovering doctors to managing appointments, we aim to make every step of your healthcare journey simpler.</p>
              <ul>
                <li><ShieldCheck /> Patient-centered healthcare</li>
                <li><ShieldCheck /> Connected hospital services</li>
                <li><ShieldCheck /> Convenient appointment management</li>
              </ul>
              <button className="public-outline-button" onClick={() => navigate('register')}>Get Started <ArrowRight size={16} /></button>
            </div>
          </div>
        </section>

        {service ? <section className="public-section public-service-detail" id="services">
          <div className="public-container">
            <button className="public-outline-button" onClick={() => { window.location.hash = '/' }}>← Back to Services</button>
            <div className="service-detail-banner"><span className="service-icon"><HeartPulse size={30} /></span><span className="public-eyebrow">HOSPITAL DEPARTMENT</span><h1>{service.name}</h1></div>
            <div className="service-detail-content"><h2>About this service</h2><p>{service.description || 'No additional information has been provided for this department.'}</p>{service.floor_location && <p><b>Location:</b> {service.floor_location}</p>}<button className="hero-primary" onClick={() => onNavigate('register')}>Create an account to book <ArrowRight size={16} /></button></div>
          </div>
        </section> : <section className="public-section public-services" id="services">
          <div className="public-container">
            <div className="public-section-heading">
              <span className="public-eyebrow">WHAT WE OFFER</span>
              <h2>Our Healthcare Services</h2>
              <p>Healthcare services designed to support your wellbeing.</p>
            </div>
            <div className="service-grid">
              {departments.map((department, index) => {
                const Icon = [Stethoscope, Activity, Microscope, HeartPulse][index % 4]
                return <article className="service-card" key={department.id}>
                  <span className="service-icon"><Icon size={25} /></span>
                  <h3>{department.name}</h3>
                  <p>{department.description || 'Explore information about this hospital department.'}</p>
                  <button onClick={() => openService(department)}>View Details <ChevronRight size={15} /></button>
                </article>
              })}
              {!departments.length && <p>Hospital department information is not currently available.</p>}
            </div>
          </div>
        </section>}

        <section className="public-section doctors-banner" id="doctors">
          <div className="public-container doctors-banner-inner">
            <div>
              <span className="public-eyebrow">OUR MEDICAL TEAM</span>
              <h2>Find the right doctor for your healthcare needs.</h2>
              <p>Explore our doctors and discover the departments available at MediCare.</p>
            </div>
            <button className="hero-primary" onClick={() => navigate('doctors')}>Explore Doctors <ArrowRight size={17} /></button>
          </div>
        </section>

        <section className="public-section" id="gallery">
          <div className="public-container">
            <div className="public-section-heading">
              <span className="public-eyebrow">OUR FACILITIES</span>
              <h2>A Look Inside MediCare</h2>
              <p>Explore our healthcare environment and facilities.</p>
            </div>
            <div className="gallery-grid">
              {gallery.map((item) => (
                <article className="gallery-card" key={item.title}>
                  <img src={item.image} alt={item.title} />
                  <div><b>{item.title}</b><ArrowRight size={17} /></div>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="public-cta">
          <div className="public-container cta-inner">
            <div><span className="public-eyebrow">YOUR HEALTH JOURNEY STARTS HERE</span><h2>Take the first step towards better healthcare.</h2><p>Create your patient account to get started.</p></div>
            <button onClick={() => navigate('register')}>Register as a Patient <ArrowRight size={17} /></button>
          </div>
        </section>
      </main>

      <footer className="public-footer">
        <div className="public-container footer-grid">
          <div className="footer-brand">
            <div className="public-logo"><span className="public-logo-icon"><HeartPulse size={24} /></span><span>MediCare<small>HOSPITAL & HEALTHCARE</small></span></div>
            <p>Connecting patients and healthcare professionals through better hospital services.</p>
          </div>
          <div><b>Quick Links</b><a href="#home">Home</a><a href="#about">About Us</a><a href="#services">Services</a><a href="#gallery">Gallery</a></div>
          <div><b>Patient Access</b><button onClick={() => navigate('track-appointment')}>Track Appointment</button><button onClick={() => navigate('doctors')}>Find Doctors</button><button onClick={() => navigate('login')}>Login</button><button onClick={() => navigate('register')}>Registration</button></div>
          <div><b>Contact</b><span><MapPin size={15} /> MediCare Hospital</span><span><Phone size={15} /> Hospital support</span></div>
        </div>
        <div className="footer-bottom">© 2026 MediCare Hospital Management. All rights reserved.</div>
      </footer>
    </div>
  )
}
