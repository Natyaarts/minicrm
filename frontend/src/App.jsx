import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import Layout from './components/Layout';
import PrivateRoute from './components/PrivateRoute';
import AccessRoute from './components/AccessRoute';
import Dashboard from './pages/Dashboard';
import SalesModule from './pages/SalesModule';
import MentorModule from './pages/MentorModule';
import StudentPortal from './pages/StudentPortal';
import AcademicModule from './pages/AcademicModule';
import AcademicCoordinatorModule from './pages/AcademicCoordinatorModule';
import TeacherModule from './pages/TeacherModule';
import AcademicTasksModule from './pages/AcademicTasksModule';
import CoursesModule from './pages/CoursesModule';
import AdminModule from './pages/AdminModule';
import PublicApplicationForm from './pages/PublicApplicationForm';
import UsersModule from './pages/UsersModule';
import SmartfloAgentsModule from './pages/SmartfloAgentsModule';
import AppIconModule from './pages/AppIconModule';
import HRMSModule from './pages/HRMSModule';
import AttendanceModule from './pages/AttendanceModule';
import PayrollModule from './pages/PayrollModule';
import LeaveModule from './pages/LeaveModule';
import AnalyticsModule from './pages/AnalyticsModule';
import TasksModule from './pages/TasksModule';
import FinanceModule from './pages/FinanceModule';
import AssetModule from './pages/AssetModule';
import EmployeeLifecycleModule from './pages/EmployeeLifecycleModule';
import PerformanceReviewModule from './pages/PerformanceReviewModule';
import CalendarModule from './pages/CalendarModule';
import Login from './pages/Login';
import PrivacyPolicy from './pages/PrivacyPolicy';
import EnrollmentModule from './pages/EnrollmentModule';
import EnrollmentSettingsModule from './pages/EnrollmentSettingsModule';

import FestiveWishesManagement from './components/FestiveWishesManagement';

function App() {
  return (
    <Router>
      <Routes>
        {/* Public Routes */}
        <Route path="/login" element={<Login />} />
        <Route path="/privacy-policy" element={<PrivacyPolicy />} />
        <Route path="/apply/:programSlug" element={<PublicApplicationForm />} />

        {/* Protected Routes */}
        <Route element={
          <PrivateRoute>
            <Layout />
          </PrivateRoute>
        }>
          <Route path="/" element={<Dashboard />} />
          <Route path="/hrms" element={<HRMSModule />} />
          <Route path="/hrms/attendance" element={<AttendanceModule />} />
          <Route path="/hrms/payroll" element={<PayrollModule />} />
          <Route path="/hrms/leaves" element={<LeaveModule />} />
          <Route path="/hrms/tasks" element={<TasksModule />} />
          <Route path="/hrms/assets" element={<AssetModule />} />
          <Route path="/hrms/performance" element={<PerformanceReviewModule />} />
          <Route path="/hrms/lifecycle" element={<EmployeeLifecycleModule />} />
          <Route path="/hrms/festive-wishes" element={<FestiveWishesManagement />} />
          <Route path="/sales" element={<SalesModule />} /> {/* Fallback/Legacy Route */}
          <Route path="/crm/dashboard" element={<SalesModule />} />
          <Route path="/crm/pipeline" element={<SalesModule />} />
          <Route path="/crm/leads" element={<SalesModule />} />
          <Route path="/crm/assigned-tasks" element={<SalesModule />} />
          <Route path="/crm/tasks" element={<SalesModule />} />
          <Route path="/crm/reminders" element={<SalesModule />} />
          <Route path="/crm/campaigns" element={<SalesModule />} />
          <Route path="/crm/reports" element={<SalesModule />} />
          <Route path="/crm/analytics" element={<SalesModule />} />
          <Route path="/mentor" element={<MentorModule />} />
          <Route path="/student" element={<StudentPortal />} />
          <Route path="/academic" element={<AcademicModule />} />
          <Route path="/academic-coordinator" element={<AcademicCoordinatorModule />} />
          <Route path="/teacher" element={<TeacherModule />} />
          <Route path="/academic-tasks" element={<AcademicTasksModule />} />
          <Route path="/academic-tasks/:taskId" element={<AcademicTasksModule />} />
          <Route path="/courses" element={<CoursesModule />} />
          {/* Academic Admin Lead page: access from Enrollment Settings (me.is_admin_lead); the page shows a message otherwise */}
          <Route path="/enrollment" element={<EnrollmentModule />} />
          {/* Admin routes: same rule as the Sidebar menu (src/auth/access.js) */}
          <Route path="/admin" element={<AccessRoute path="/admin"><AdminModule /></AccessRoute>} />
          <Route path="/crm/builder" element={<AccessRoute path="/crm/builder"><AdminModule /></AccessRoute>} />
          <Route path="/users" element={<AccessRoute path="/users"><UsersModule /></AccessRoute>} />
          <Route path="/admin/smartflo-agents" element={<AccessRoute path="/admin/smartflo-agents"><SmartfloAgentsModule /></AccessRoute>} />
          <Route path="/admin/app-icon" element={<AccessRoute path="/admin/app-icon"><AppIconModule /></AccessRoute>} />
          <Route path="/admin/enrollment" element={<AccessRoute path="/admin/enrollment"><EnrollmentSettingsModule /></AccessRoute>} />
          <Route path="/analytics" element={<AnalyticsModule />} />
          <Route path="/calendar" element={<CalendarModule />} />
          <Route path="/finance" element={<AccessRoute path="/finance"><FinanceModule /></AccessRoute>} />
        </Route>
      </Routes>
    </Router>
  );
}

export default App;
