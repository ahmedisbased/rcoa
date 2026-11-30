import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { IoMenu, IoClose } from 'react-icons/io5';
import UserProfile from '../UserProfile/userprofile';
import logo from '../../assets/images/ubl-logo.png';
import { clearAuthSession, hasPermission } from '../../services/authPermissions';
import { logoutUser } from '../../services/authService';
import './navbar.scss';

const NavBar = () => {
    const [isOpen, setIsOpen] = useState(false);
    const navigate = useNavigate();
    const location = useLocation();
    const isRcoaActive = location.pathname.startsWith('/rcoa');

    const toRcoa = () => {
        navigate('/rcoa');
        setIsOpen(false);
    };

    const handleLogout = async () => {
        await logoutUser();
        clearAuthSession();
        setIsOpen(false);
        navigate('/login');
    };

    return (
        <nav className="border-bottom border-secondary">
            <div className="navbar-left">
                <img src={logo} alt="UBL Logo" className="logo" onClick={toRcoa} /> RCOA
            </div>
            <div className="hamburger" onClick={() => setIsOpen(!isOpen)}>
                {isOpen ? <IoClose size={24} /> : <IoMenu size={24} />}
            </div>
            <div className={`nav-items ${isOpen ? 'open' : ''}`}>
                {hasPermission('RCOA') && (
                    <div className="admin-view-toggle" role="group" aria-label="RCOA navigation">
                        <button
                            type="button"
                            className={`toggle-btn ${isRcoaActive ? 'active' : ''}`}
                            onClick={toRcoa}
                            aria-pressed={isRcoaActive}
                        >
                            RCOA
                        </button>
                    </div>
                )}
                <UserProfile onLogout={handleLogout} />
                <button className="mobile-logout-btn" onClick={handleLogout}>
                    Logout
                </button>
            </div>
        </nav>
    );
};

export default NavBar;
