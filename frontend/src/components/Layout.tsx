import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  CalendarDays, ChevronLeft, ChevronRight,
  Clock, GraduationCap, LogOut, Settings, Users, MapPin, KeyRound
} from 'lucide-react';
import logoImg from '../assets/logo.png';

export function Layout() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [collapsed, setCollapsed] = useState(false);

  function logout() {
    localStorage.removeItem('nitatime_token');
    qc.clear();
    navigate('/login', { replace: true });
  }

  return (
    <div className="flex min-h-screen">
      {/* Sidebar */}
      <aside
        className={`flex-shrink-0 flex flex-col border-r border-slate-200 bg-white
                   transition-all duration-200 ${collapsed ? 'w-14' : 'w-56'}`}
        style={{ position: 'sticky', top: 0, height: '100vh' }}
      >
        {/* Logo */}
        <div className={`flex items-center gap-2.5 px-3.5 py-3.5 border-b border-slate-200
                        ${collapsed ? 'justify-center' : ''}`}>
          <img
            src={logoImg}
            alt="NitaTime Logo"
            className="w-8 h-8 rounded-lg object-contain flex-shrink-0 shadow-sm"
          />
          {!collapsed && (
            <span className="font-bold text-slate-900 text-sm tracking-tight">NitaTime</span>
          )}
        </div>

        {/* Navigation */}
        <nav className="flex-1 p-2 space-y-0.5 overflow-y-auto">
          <NavLink to="/timetable" className={({ isActive }) =>
            `nav-link ${isActive ? 'active' : ''} ${collapsed ? 'justify-center px-2' : ''}`
          }>
            <CalendarDays size={16} />
            {!collapsed && 'Timetable'}
          </NavLink>

          {/* Settings group */}
          {!collapsed && (
            <p className="text-[10px] font-semibold uppercase tracking-widest text-slate-500 px-3 pt-4 pb-1">
              Settings
            </p>
          )}
          {collapsed && <div className="border-t border-slate-200 my-2" />}

          <NavLink to="/settings/batches" className={({ isActive }) =>
            `nav-link ${isActive ? 'active' : ''} ${collapsed ? 'justify-center px-2' : ''}`
          }>
            <GraduationCap size={16} />
            {!collapsed && 'Batches'}
          </NavLink>

          <NavLink to="/settings/faculty" className={({ isActive }) =>
            `nav-link ${isActive ? 'active' : ''} ${collapsed ? 'justify-center px-2' : ''}`
          }>
            <Users size={16} />
            {!collapsed && 'Faculty'}
          </NavLink>
          <NavLink to="/settings/time-slots" className={({ isActive }) =>
            `nav-link ${isActive ? 'active' : ''} ${collapsed ? 'justify-center px-2' : ''}`
          }>
            <Clock size={16} />
            {!collapsed && 'Time Slots'}
          </NavLink>
          <NavLink to="/settings/days" className={({ isActive }) =>
            `nav-link ${isActive ? 'active' : ''} ${collapsed ? 'justify-center px-2' : ''}`
          }>
            <Settings size={16} />
            {!collapsed && 'Active Days'}
          </NavLink>
          <NavLink to="/settings/rooms" className={({ isActive }) =>
            `nav-link ${isActive ? 'active' : ''} ${collapsed ? 'justify-center px-2' : ''}`
          }>
            <MapPin size={16} />
            {!collapsed && 'Rooms'}
          </NavLink>
          <NavLink to="/settings/password" className={({ isActive }) =>
            `nav-link ${isActive ? 'active' : ''} ${collapsed ? 'justify-center px-2' : ''}`
          }>
            <KeyRound size={16} />
            {!collapsed && 'Password'}
          </NavLink>
        </nav>

        {/* Footer */}
        <div className={`p-2 border-t border-slate-200 flex flex-col gap-1`}>
          <button
            onClick={() => setCollapsed(!collapsed)}
            className={`nav-link ${collapsed ? 'justify-center px-2' : ''}`}
          >
            {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
            {!collapsed && 'Collapse'}
          </button>
          <button
            onClick={logout}
            className={`nav-link text-red-600 hover:text-red-700 hover:bg-red-50
                       ${collapsed ? 'justify-center px-2' : ''}`}
          >
            <LogOut size={16} />
            {!collapsed && 'Logout'}
          </button>
        </div>
      </aside>

      {/* Main content */}
      <main className="flex-1 overflow-auto">
        <Outlet />
      </main>
    </div>
  );
}
