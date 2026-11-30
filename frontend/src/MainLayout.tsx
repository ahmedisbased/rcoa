import { Outlet } from 'react-router-dom';
import Navbar from './components/Navbar/navbar';

const MainLayout = () => (
    <>
        <Navbar />
        <main>
            <Outlet />
        </main>
    </>
);

export default MainLayout;
