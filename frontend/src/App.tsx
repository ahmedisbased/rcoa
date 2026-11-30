import { BrowserRouter as Router, Routes, Route } from 'react-router-dom';
import MainLayout from './MainLayout';
import Login from './pages/Login/login';
import NotFound from './pages/NotFound/notfound';
import Rcoa from './pages/Rcoa/rcoa';
import PermissionRoute from './components/Auth/PermissionRoute';

function App() {
  return (
    <Router>
      <Routes>
        <Route path="/" element={<Login />} />
        <Route path="/login" element={<Login />} />
        <Route element={<MainLayout />}>
          <Route
            path="/rcoa"
            element={
              <PermissionRoute permission="RCOA">
                <Rcoa />
              </PermissionRoute>
            }
          />
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Router>
  );
}

export default App;
