import { lazy, Suspense } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import { ProtectedRoute } from "./ProtectedRoute";
import AppLayout from "@/components/layout/AppLayout";
import PageLoader from "@/components/ui/PageLoader";

// Kode setiap halaman diunduh saat halaman itu pertama kali dibuka
const LoginPage = lazy(() => import("@/pages/auth/LoginPage"));
const DashboardPage = lazy(() => import("@/pages/dashboard/DashboardPage"));
const ComponentListPage = lazy(() => import("@/pages/inventory/ComponentListPage"));
const ComponentDetailPage = lazy(() => import("@/pages/inventory/ComponentDetailPage"));
const ItemListPage = lazy(() => import("@/pages/inventory/ItemListPage"));
const OfficerListPage = lazy(() => import("@/pages/officers/OfficerListPage"));
const BorrowerListPage = lazy(() => import("@/pages/borrowers/BorrowerListPage"));
const UptListPage = lazy(() => import("@/pages/upts/UptListPage"));
const TransactionListPage = lazy(() => import("@/pages/borrow/TransactionListPage"));
const TransactionDetailPage = lazy(() => import("@/pages/borrow/TransactionDetailPage"));
const TransactionFormPage = lazy(() => import("@/pages/borrow/TransactionFormPage"));
const ReturnListPage = lazy(() => import("@/pages/returns/ReturnListPage"));
const ReturnDetailPage = lazy(() => import("@/pages/returns/ReturnDetailPage"));
const ReturnFormPage = lazy(() => import("@/pages/returns/ReturnFormPage"));
const MaintenanceListPage = lazy(() => import("@/pages/maintenance/MaintenanceListPage"));
const HandoverListPage = lazy(() => import("@/pages/handovers/HandoverListPage"));
const HandoverDetailPage = lazy(() => import("@/pages/handovers/HandoverDetailPage"));
const HandoverFormPage = lazy(() => import("@/pages/handovers/HandoverFormPage"));
const UserListPage = lazy(() => import("@/pages/users/UserListPage"));
const ActivityLogListPage = lazy(() => import("@/pages/activity-logs/ActivityLogListPage"));

export default function AppRouter() {
  return (
    <Routes>
      <Route path="/login" element={<Suspense fallback={<PageLoader />}><LoginPage /></Suspense>} />

      {/* Semua role — public read */}
      <Route element={<ProtectedRoute><AppLayout /></ProtectedRoute>}>
        <Route index element={<DashboardPage />} />

        <Route path="inventory/components" element={<ComponentListPage />} />
        <Route path="inventory/components/:id" element={<ComponentDetailPage />} />
        <Route path="inventory/items" element={<ItemListPage />} />

        <Route path="officers" element={<OfficerListPage />} />
        <Route path="borrowers" element={<BorrowerListPage />} />
        <Route path="upts" element={<UptListPage />} />

        <Route path="borrow/transactions" element={<TransactionListPage />} />
        <Route path="borrow/transactions/:id" element={<TransactionDetailPage />} />

        <Route path="returns" element={<ReturnListPage />} />
        <Route path="returns/:id" element={<ReturnDetailPage />} />

        <Route path="maintenance" element={<MaintenanceListPage />} />

        <Route path="handovers" element={<HandoverListPage />} />
        <Route path="handovers/:id" element={<HandoverDetailPage />} />
      </Route>

      {/* Form routes — perlu login */}
      <Route element={<ProtectedRoute requireAuth><AppLayout /></ProtectedRoute>}>
        <Route path="borrow/transactions/new" element={<TransactionFormPage />} />
        <Route path="returns/new" element={<ReturnFormPage />} />
      </Route>

      {/* Admin only */}
      <Route element={<ProtectedRoute adminOnly><AppLayout /></ProtectedRoute>}>
        <Route path="users" element={<UserListPage />} />
        <Route path="handovers/new" element={<HandoverFormPage />} />
        <Route path="handovers/:id/edit" element={<HandoverFormPage />} />
        <Route path="borrow/transactions/:id/edit" element={<TransactionFormPage />} />
        <Route path="activity-logs" element={<ActivityLogListPage />} />
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
