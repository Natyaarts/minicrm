import React, { useState, useEffect } from 'react';
import api from '../api/axios';
import { motion } from 'framer-motion';
import { Plus, X, Search, BarChart, Calendar, DollarSign, Users, ExternalLink, Edit2, Trash2, Link, Upload, TrendingUp, CheckCircle, Clock, Download, ArrowUpDown, ChevronLeft, ChevronRight, Phone, Layers, Megaphone, CheckSquare, AlertCircle, UserPlus } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import TransferOwnershipOption from './TransferOwnershipOption';
import { canTransferLeadOwnership, confirmOwnershipTransfer } from '../utils/leadOwnership';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip, ResponsiveContainer } from 'recharts';

const CRMCampaigns = ({ onLeadClick }) => {
    const { user: authUser } = useAuth();
    const canAssignTasks = ['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(authUser?.role) || authUser?.is_manager;
    // Same check as LeadTasksManagement (the backend enforces it too: 403 for anyone else)
    const canTransferOwnership = canTransferLeadOwnership(authUser);
    
    // Tab State
    const [activeTab, setActiveTab] = useState('assigned'); 
    const [hasDefaulted, setHasDefaulted] = useState(false);

    useEffect(() => {
        if (authUser && !hasDefaulted) {
            const canManage = ['SUPER_ADMIN', 'ADMIN', 'MARKETER'].includes(authUser.role);
            if (canManage) {
                setActiveTab('dashboard');
            } else {
                setActiveTab('assigned');
            }
            setHasDefaulted(true);
        }
    }, [authUser, hasDefaulted]);

    useEffect(() => {
        if (authUser) {
            const canManage = ['SUPER_ADMIN', 'ADMIN', 'MARKETER'].includes(authUser.role);
            if (!canManage && (activeTab === 'dashboard' || activeTab === 'campaigns')) {
                setActiveTab('assigned');
            }
        }
    }, [authUser, activeTab]);

    // Data States
    const [campaigns, setCampaigns] = useState([]);
    const [loading, setLoading] = useState(true);
    
    // Dashboard Data
    const [dashboardData, setDashboardData] = useState(null);
    const [dashboardLoading, setDashboardLoading] = useState(true);
    const [dashboardStartDate, setDashboardStartDate] = useState('');
    const [dashboardEndDate, setDashboardEndDate] = useState('');
    
    // Assigned Dashboard Data
    const [assignedStats, setAssignedStats] = useState(null);
    const [assignedStatsLoading, setAssignedStatsLoading] = useState(false);

    // Leads Data
    const [leads, setLeads] = useState([]);
    const [leadsLoading, setLeadsLoading] = useState(true);
    const [currentPage, setCurrentPage] = useState(1);
    const [totalPages, setTotalPages] = useState(1);
    const [totalLeadsCount, setTotalLeadsCount] = useState(0);
    const [sortOrder, setSortOrder] = useState('desc');
    const [salesUsers, setSalesUsers] = useState([]);
    const [pipelineStages, setPipelineStages] = useState({});
    const [leadsStartDate, setLeadsStartDate] = useState('');
    const [leadsEndDate, setLeadsEndDate] = useState('');
    const [selectedAssigneeFilter, setSelectedAssigneeFilter] = useState('');
    const [selectedStageFilter, setSelectedStageFilter] = useState('');
    const [selectedSectionFilter, setSelectedSectionFilter] = useState(''); // '' = All, 'REGULAR' = Regular, 'CAREER_ACADEMY' = Career Academy
    const [selectedCampaignFilter, setSelectedCampaignFilter] = useState('');
    
    // Popup Modal States for KPI Dashboard Clicking
    const [popupLeads, setPopupLeads] = useState([]);
    const [popupLoading, setPopupLoading] = useState(false);
    const [activePopupType, setActivePopupType] = useState(null); // 'assigned' | 'contacted' | 'pending' | 'converted' | 'talk_time'
    const [popupPage, setPopupPage] = useState(1);
    const [popupTotalCount, setPopupTotalCount] = useState(0);
    const [popupSearch, setPopupSearch] = useState('');
    const [popupSalesRep, setPopupSalesRep] = useState('');
    const [popupCampaign, setPopupCampaign] = useState('');
    const [popupSection, setPopupSection] = useState('');
    const [popupStartDate, setPopupStartDate] = useState('');
    const [popupEndDate, setPopupEndDate] = useState('');
    const [showAllPipelineStages, setShowAllPipelineStages] = useState(false);
    const [showAllAgents, setShowAllAgents] = useState(false);
    
    // UI States for Campaigns
    const [searchTerm, setSearchTerm] = useState('');
    const [campaignSectionFilter, setCampaignSectionFilter] = useState('');
    const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
    const [editingCampaign, setEditingCampaign] = useState(null);
    const [isWebhooksModalOpen, setIsWebhooksModalOpen] = useState(false);
    const [webhooks, setWebhooks] = useState([]);
    
    // Bulk Upload state
    const [isUploadModalOpen, setIsUploadModalOpen] = useState(false);
    const [uploadFile, setUploadFile] = useState(null);
    const [uploadCampaignId, setUploadCampaignId] = useState('');
    const [uploadProgramId, setUploadProgramId] = useState('');
    const [isUploading, setIsUploading] = useState(false);
    const [programs, setPrograms] = useState([]);
    
    // Edit Lead state
    const [editingLead, setEditingLead] = useState(null);
    const [leadFormData, setLeadFormData] = useState({
        first_name: '', last_name: '', email: '', mobile: '', lead_status: ''
    });
    const [isSavingLead, setIsSavingLead] = useState(false);
    // Status the Edit Lead form opened with (to send only a real change for working-access users)
    const [editingLeadInitialStatus, setEditingLeadInitialStatus] = useState('');
    // Working access (open task on someone else's lead): only the pipeline status may be edited
    const isWorkingAccessLeadEdit = Boolean(editingLead?.working_access_only);
    
    // Form state
    const [formData, setFormData] = useState({
        name: '', platform: 'OTHER', status: 'ACTIVE', 
        budget: '', start_date: '', end_date: '', description: '', section: 'BOTH',
        // Meta Facebook Lead Ads fields
        meta_page_id: '', meta_form_id: '', meta_ad_id: '',
        meta_pixel_id: '', meta_access_token: '', meta_auto_import: false,
        // Google Sheets fields
        google_spreadsheet_id: '', google_sheet_name: '',
        google_auto_sync: false,
        auto_assign_to: []
    });

    // Bulk Assignment state
    const [selectedLeads, setSelectedLeads] = useState([]);
    const [assignSalesUserId, setAssignSalesUserId] = useState('');
    const [isAssigning, setIsAssigning] = useState(false);

    // Assign as Task state
    const [showAssignTaskModal, setShowAssignTaskModal] = useState(false);
    const [taskName, setTaskName] = useState('');
    const [taskAssignee, setTaskAssignee] = useState('');
    const [creatingTask, setCreatingTask] = useState(false);
    const [taskError, setTaskError] = useState('');
    // "Also transfer lead ownership to the task assignee" (managers / admins only; default unticked)
    const [transferOwnership, setTransferOwnership] = useState(false);
    // Lead rows seen on any page, by id, so leads selected on other pages still show their name in the task modal
    const [leadCache, setLeadCache] = useState({});

    // "Add Lead Manually" (Super Admin, Head - Sales, Sales Team Lead; the backend enforces it too)
    const canAddManualLead = Boolean(authUser?.can_add_manual_lead);
    const EMPTY_MANUAL_LEAD = {
        section: '', campaign_id: '', first_name: '', last_name: '', country_code: '+91',
        phone: '', email: '', city: '', course: '', assigned_to: '', note: ''
    };
    const [isManualLeadOpen, setIsManualLeadOpen] = useState(false);
    const [manualLead, setManualLead] = useState(EMPTY_MANUAL_LEAD);
    const [manualOptions, setManualOptions] = useState(null);
    const [manualOptionsLoading, setManualOptionsLoading] = useState(false);
    const [manualSaving, setManualSaving] = useState(false);
    const [manualError, setManualError] = useState('');
    const [manualResult, setManualResult] = useState(null);
    const [manualDuplicate, setManualDuplicate] = useState(null); // 409 body: matched_field, crm_id, owner, deleted, can_view[, status, lead_id]
    const [manualCcWarning, setManualCcWarning] = useState(null); // { fullNumber, cc } when the phone starts with the country code

    // Campaign Report States
    const [selectedReportCampaign, setSelectedReportCampaign] = useState(null);
    const [campaignReportData, setCampaignReportData] = useState(null);
    const [campaignReportLoading, setCampaignReportLoading] = useState(false);

    const fetchCampaignReport = async (campaignId) => {
        setCampaignReportLoading(true);
        setSelectedReportCampaign(campaignId);
        try {
            const response = await api.get(`crm/campaigns/${campaignId}/report/`);
            setCampaignReportData(response.data);
        } catch (error) {
            console.error("Error fetching campaign report:", error);
            alert("Could not fetch campaign report. Please try again.");
        } finally {
            setCampaignReportLoading(false);
        }
    };

    // Google Sheets integration state
    const [googleSheets, setGoogleSheets] = useState([]);
    const [isLoadingSheets, setIsLoadingSheets] = useState(false);
    const [isSyncingSheets, setIsSyncingSheets] = useState(false);
    const [forceFullSync, setForceFullSync] = useState(false);

    const handleConnectGoogle = async () => {
        if (!editingCampaign?.id) {
            alert("Please save this campaign first before connecting to Google Sheets.");
            return;
        }
        try {
            const res = await api.get(`crm/google/auth-url/?campaign_id=${editingCampaign.id}`);
            if (res.data?.url) {
                window.location.href = res.data.url;
            }
        } catch (error) {
            console.error("Failed to fetch Google auth URL", error);
            alert("Failed to start Google authentication.");
        }
    };

    const fetchGoogleSheetsList = async () => {
        if (!editingCampaign?.id) return;
        setIsLoadingSheets(true);
        try {
            const res = await api.get(`crm/google/spreadsheets/?campaign_id=${editingCampaign.id}`);
            setGoogleSheets(res.data?.files || []);
        } catch (error) {
            console.error("Failed to list Google spreadsheets", error);
        } finally {
            setIsLoadingSheets(false);
        }
    };

    const handleSyncGoogleSheet = async () => {
        if (!editingCampaign?.id) return;
        setIsSyncingSheets(true);
        try {
            const res = await api.post('crm/google/sync/', {
                campaign_id: editingCampaign.id,
                spreadsheet_id: formData.google_spreadsheet_id,
                sheet_name: formData.google_sheet_name || 'Sheet1',
                force_full_sync: forceFullSync
            });
            alert(`Sync complete! Imported: ${res.data?.imported || 0}, Skipped/Duplicates: ${res.data?.skipped || 0}`);
            setForceFullSync(false);
            fetchLeads();
        } catch (error) {
            console.error("Failed to sync Google Sheets", error);
            alert(error.response?.data?.error || "Failed to import rows from sheet.");
        } finally {
            setIsSyncingSheets(false);
        }
    };

    useEffect(() => {
        const isGoogleSheetsCampaign = editingCampaign?.id && (
            formData.platform === 'OTHER' ||
            formData.platform === 'GOOGLE' ||
            Boolean(formData.google_spreadsheet_id)
        );
        if (isGoogleSheetsCampaign && activeTab === 'campaigns') {
            fetchGoogleSheetsList();
        }
    }, [editingCampaign?.id, formData.platform, formData.google_spreadsheet_id, activeTab]);

    useEffect(() => {
        if (activeTab === 'dashboard') {
            fetchDashboardData();
        } else if (activeTab === 'campaigns') {
            fetchCampaigns();
            fetchWebhooks();
            fetchPrograms();
            fetchSalesUsers();
        } else if (activeTab === 'leads' || activeTab === 'assigned') {
            fetchSalesUsers();
            fetchPipelineStages();
            fetchPrograms();
            fetchCampaigns(); // needed for campaign filter dropdown
        }
    }, [activeTab]);

    useEffect(() => {
        if (selectedSectionFilter && selectedCampaignFilter && campaigns.length > 0) {
            const selectedCamp = campaigns.find(c => String(c.id) === String(selectedCampaignFilter));
            if (!selectedCamp || (selectedCamp.section || '').toUpperCase() !== selectedSectionFilter.toUpperCase()) {
                setSelectedCampaignFilter('');
            }
        }
    }, [selectedSectionFilter, selectedCampaignFilter, campaigns]);

    useEffect(() => {
        if (popupSection && popupCampaign && campaigns.length > 0) {
            const selectedCamp = campaigns.find(c => String(c.id) === String(popupCampaign));
            if (!selectedCamp || (selectedCamp.section || '').toUpperCase() !== popupSection.toUpperCase()) {
                setPopupCampaign('');
            }
        }
    }, [popupSection, popupCampaign, campaigns]);

    useEffect(() => {
        if (activeTab === 'leads' || activeTab === 'assigned') {
            fetchLeads(leadsStartDate, leadsEndDate, selectedAssigneeFilter, searchTerm, selectedStageFilter, selectedSectionFilter, selectedCampaignFilter);
            fetchAssignedStats(leadsStartDate, leadsEndDate, selectedAssigneeFilter, selectedSectionFilter, selectedCampaignFilter, searchTerm, selectedStageFilter);
        }
    }, [activeTab, currentPage, leadsStartDate, leadsEndDate, selectedAssigneeFilter, searchTerm, selectedStageFilter, selectedSectionFilter, selectedCampaignFilter]);

    const fetchDashboardData = async (start = dashboardStartDate, end = dashboardEndDate) => {
        setDashboardLoading(true);
        try {
            let url = 'crm/marketing-dashboard/';
            const params = new URLSearchParams();
            if (start) params.append('start_date', start);
            if (end) params.append('end_date', end);
            if (params.toString()) url += `?${params.toString()}`;
            
            const res = await api.get(url);
            setDashboardData(res.data);
        } catch (error) {
            console.error('Error fetching marketing dashboard data:', error);
        } finally {
            setDashboardLoading(false);
        }
    };

    const fetchAssignedStats = async (
        startDate = leadsStartDate,
        endDate = leadsEndDate,
        assignee = selectedAssigneeFilter,
        section = selectedSectionFilter,
        campaignId = selectedCampaignFilter,
        search = searchTerm,
        stage = selectedStageFilter
    ) => {
        setAssignedStatsLoading(true);
        try {
            let url = 'crm/dashboard-stats/';
            const params = new URLSearchParams();
            if (activeTab === 'leads') params.append('campaign_only', 'true');
            if (startDate) params.append('start_date', startDate);
            if (endDate) params.append('end_date', endDate);
            if (stage !== 'DUPLICATE') {
                if (activeTab === 'assigned' && !assignee) params.append('assigned_to', 'assigned');
                else if (assignee) params.append('assigned_to', assignee);
            }
            if (section) params.append('sales_section', section);
            if (campaignId) params.append('campaign_id', campaignId);
            if (search) params.append('search', search);
            if (params.toString()) url += `?${params.toString()}`;
            
            const res = await api.get(url);
            setAssignedStats(res.data);
        } catch (error) {
            console.error('Error fetching assigned dashboard stats:', error);
        } finally {
            setAssignedStatsLoading(false);
        }
    };

    const fetchCampaigns = async () => {
        setLoading(true);
        try {
            const res = await api.get('crm/campaigns/');
            setCampaigns(res.data.results || res.data || []);
        } catch (error) {
            console.error('Error fetching campaigns:', error);
            setCampaigns([]);
        } finally {
            setLoading(false);
        }
    };
    
    const fetchPrograms = async () => {
        try {
            const res = await api.get('programs/');
            setPrograms(res.data.results || res.data || []);
        } catch (error) {
            console.error('Error fetching programs:', error);
        }
    };
    
    const fetchLeads = async (
        startDate = leadsStartDate,
        endDate = leadsEndDate,
        assignee = selectedAssigneeFilter,
        search = searchTerm,
        stage = selectedStageFilter,
        section = selectedSectionFilter,
        campaignId = selectedCampaignFilter
    ) => {
        setLeadsLoading(true);
        try {
            let url = `students/?page=${currentPage}`;
            if (activeTab === 'leads') {
                url += `&campaign_only=true`;
            }
            if (stage !== 'DUPLICATE') {
                if (activeTab === 'assigned' && !assignee) {
                    url += `&assigned_to=assigned`;
                } else if (assignee) {
                    url += `&assigned_to=${assignee}`;
                }
            }
            if (startDate) url += `&start_date=${startDate}`;
            if (endDate) url += `&end_date=${endDate}`;
            if (search) url += `&search=${encodeURIComponent(search)}`;
            if (section) url += `&sales_section=${encodeURIComponent(section)}`;
            if (campaignId) url += `&campaign_id=${encodeURIComponent(campaignId)}`;
            if (stage) {
                url += `&lead_status=${encodeURIComponent(stage)}`;
            }

            console.log('[fetchLeads] URL:', url);
            const res = await api.get(url);
            const leadRows = res.data.results || res.data || [];
            setLeads(leadRows);
            setLeadCache(prev => {
                const next = { ...prev };
                leadRows.forEach(l => { next[l.id] = l; });
                return next;
            });
            if (res.data.count !== undefined) {
                setTotalLeadsCount(res.data.count);
                setTotalPages(Math.ceil(res.data.count / 20));
            }
        } catch (error) {
            console.error('Error fetching leads:', error);
        } finally {
            setLeadsLoading(false);
        }
    };
    
    const openPopup = (type) => {
        setPopupSearch('');
        setPopupSalesRep(selectedAssigneeFilter || '');
        setPopupCampaign(selectedCampaignFilter || '');
        setPopupSection(selectedSectionFilter || '');
        setPopupStartDate(leadsStartDate || '');
        setPopupEndDate(leadsEndDate || '');
        setPopupPage(1);
        setActivePopupType(type);
    };
    
    const fetchPopupData = async (type, page = 1) => {
        setPopupLoading(true);
        try {
            let url = '';
            if (type === 'talk_time') {
                url = `crm/interactions/?interaction_type=CALL&page=${page}`;
                if (popupSalesRep && popupSalesRep !== 'assigned') {
                    url += `&assigned_to=${popupSalesRep}`;
                } else if (popupSalesRep === 'assigned') {
                    url += `&assigned_to=assigned`;
                }
                if (popupStartDate) url += `&start_date=${popupStartDate}`;
                if (popupEndDate) url += `&end_date=${popupEndDate}`;
                if (popupSection) url += `&sales_section=${encodeURIComponent(popupSection)}`;
                if (popupCampaign) url += `&campaign_id=${encodeURIComponent(popupCampaign)}`;
                if (popupSearch) url += `&search=${encodeURIComponent(popupSearch)}`;
            } else {
                url = `students/?page=${page}`;
                if (popupSalesRep && popupSalesRep !== 'assigned') {
                    url += `&assigned_to=${popupSalesRep}`;
                } else if (popupSalesRep === 'assigned' || activeTab === 'assigned') {
                    url += `&assigned_to=assigned`;
                }
                if (popupStartDate) url += `&start_date=${popupStartDate}`;
                if (popupEndDate) url += `&end_date=${popupEndDate}`;
                if (popupSection) url += `&sales_section=${encodeURIComponent(popupSection)}`;
                if (popupCampaign) url += `&campaign_id=${encodeURIComponent(popupCampaign)}`;
                if (popupSearch) url += `&search=${encodeURIComponent(popupSearch)}`;
                
                if (type === 'assigned') {
                    url += `&hide_converted=true&hide_dropped=true`;
                } else if (type === 'contacted') {
                    url += `&contacted=true`;
                } else if (type === 'converted') {
                    url += `&lead_status=ENROLLED`;
                }
            }

            const res = await api.get(url);
            const dataList = res.data.results || res.data || [];
            
            setPopupLeads(dataList);
            setPopupTotalCount(res.data.count !== undefined ? res.data.count : dataList.length);
        } catch (err) {
            console.error("Failed to fetch popup data", err);
            setPopupLeads([]);
            setPopupTotalCount(0);
        } finally {
            setPopupLoading(false);
        }
    };

    const handlePopupPageChange = (newPage) => {
        setPopupPage(newPage);
    };

    useEffect(() => {
        if (activePopupType) {
            fetchPopupData(activePopupType, popupPage);
        }
    }, [activePopupType, popupPage, popupSearch, popupSalesRep, popupCampaign, popupSection, popupStartDate, popupEndDate]);
    
    const fetchSalesUsers = async () => {
        try {
            const res = await api.get('crm/sales-users/');
            setSalesUsers(res.data || []);
        } catch (error) {
            console.error('Error fetching sales users:', error);
        }
    };

    const fetchPipelineStages = async () => {
        try {
            const res = await api.get('crm/stages/');
            const stagesData = res.data.results || res.data || [];
            const stageMap = {};
            stagesData.forEach(stage => {
                stageMap[stage.id] = stage.name;
            });
            setPipelineStages(stageMap);
        } catch(err) {
            console.error('Error fetching pipeline stages:', err);
        }
    };
    const handleDeleteLead = async (leadId) => {
        if (!window.confirm("Are you sure you want to permanently delete this lead?")) {
            return;
        }
        try {
            await api.delete(`students/${leadId}/`);
            // Refresh leads list and stats with all active filters
            fetchLeads(leadsStartDate, leadsEndDate, selectedAssigneeFilter, searchTerm, selectedStageFilter, selectedSectionFilter, selectedCampaignFilter);
            fetchAssignedStats(leadsStartDate, leadsEndDate, selectedAssigneeFilter, selectedSectionFilter, selectedCampaignFilter, searchTerm, selectedStageFilter);
            // Refresh dashboard data as well
            if (['SUPER_ADMIN', 'ADMIN', 'MARKETER'].includes(authUser?.role)) {
                fetchDashboardData(dashboardStartDate, dashboardEndDate);
            }
        } catch (error) {
            console.error('Error deleting lead:', error);
            const statusText = error.response ? ` (Status: ${error.response.status})` : '';
            const detailMsg = error.response?.data?.detail || error.response?.data?.error || error.message;
            alert(`Failed to delete lead${statusText}: ${detailMsg}`);
        }
    };

    const fetchWebhooks = async () => {
        try {
            const res = await api.get('crm/webhook-endpoints/');
            setWebhooks(res.data.results || res.data || []);
        } catch (error) {
            console.error('Error fetching webhooks:', error);
        }
    };

    const filterAutoAssignBySection = (selectedIds, sectionValue) => {
        if (!Array.isArray(selectedIds)) return [];
        if (sectionValue !== 'REGULAR' && sectionValue !== 'CAREER_ACADEMY') return selectedIds;
        if (!Array.isArray(salesUsers) || salesUsers.length === 0) return selectedIds;
        const eligibleIds = new Set(
            salesUsers
                .filter(u => {
                    if (sectionValue === 'CAREER_ACADEMY') {
                        return u.sales_section === 'CAREER_ACADEMY' || u.sales_section === 'BOTH';
                    }
                    if (sectionValue === 'REGULAR') {
                        return u.sales_section === 'REGULAR' || u.sales_section === 'BOTH';
                    }
                    return true;
                })
                .map(u => u.id)
        );
        return selectedIds.filter(id => eligibleIds.has(id));
    };

    const handleSaveCampaign = async (e) => {
        e.preventDefault();
        try {
            const payload = {
                ...formData,
                auto_assign_to: filterAutoAssignBySection(formData.auto_assign_to, formData.section)
            };
            if (!payload.start_date) payload.start_date = null;
            if (!payload.end_date) payload.end_date = null;
            if (!payload.budget) payload.budget = 0;

            if (editingCampaign) {
                await api.put(`crm/campaigns/${editingCampaign.id}/`, payload);
            } else {
                await api.post('crm/campaigns/', payload);
            }
            
            setIsCreateModalOpen(false);
            setEditingCampaign(null);
            setFormData({
                name: '', platform: 'OTHER', status: 'ACTIVE', 
                budget: '', start_date: '', end_date: '', description: '', section: 'BOTH',
                meta_page_id: '', meta_form_id: '', meta_ad_id: '',
                meta_pixel_id: '', meta_access_token: '', meta_auto_import: false,
                google_spreadsheet_id: '', google_sheet_name: '',
                google_auto_sync: false,
                auto_assign_to: []
            });
            fetchCampaigns();
        } catch (error) {
            console.error('Error saving campaign:', error);
            alert('Failed to save campaign');
        }
    };

    // Progress stats state
    const [uploadStats, setUploadStats] = useState(null);

    const handleBulkUpload = async (e) => {
        e.preventDefault();
        if (!uploadFile || !uploadCampaignId) {
            alert('Please select a campaign and a spreadsheet file.');
            return;
        }

        const isExcel = /\.(xlsx|xls)$/i.test(uploadFile.name || '');
        if (isExcel) {
            setIsUploading(true);
            setUploadStats({
                total: 1,
                processed: 0,
                success: 0,
                duplicates: 0,
                failed: 0,
                errors: []
            });
            try {
                const formDataObj = new FormData();
                formDataObj.append('file', uploadFile);
                if (uploadProgramId) formDataObj.append('program_id', uploadProgramId);
                const res = await api.post(`crm/campaigns/${uploadCampaignId}/bulk_upload/`, formDataObj, {
                    headers: { 'Content-Type': 'multipart/form-data' }
                });
                const totalRows = res.data.total ?? ((res.data.added_count || 0) + (res.data.duplicate_count || 0) + (res.data.skipped_count || 0));
                setUploadStats({
                    total: totalRows || 1,
                    processed: totalRows || 1,
                    success: res.data.added_count || 0,
                    duplicates: res.data.duplicate_count || 0,
                    failed: res.data.skipped_count || 0,
                    errors: []
                });
                if (activeTab === 'dashboard') fetchDashboardData();
                if (activeTab === 'leads' || activeTab === 'assigned') {
                    fetchLeads();
                    fetchAssignedStats();
                }
                fetchCampaigns();
            } catch (err) {
                alert(err.response?.data?.error || 'Failed to upload spreadsheet file.');
                setUploadStats(null);
            } finally {
                setIsUploading(false);
            }
            return;
        }

        import('papaparse').then((Papa) => {
            setIsUploading(true);
            setUploadStats({
                total: 0,
                processed: 0,
                success: 0,
                duplicates: 0,
                failed: 0,
                errors: []
            });

            Papa.default.parse(uploadFile, {
                header: true,
                skipEmptyLines: true,
                complete: async (results) => {
                    const rows = results.data;
                    const totalRows = rows.length;
                    
                    setUploadStats(prev => ({ ...prev, total: totalRows }));

                    // Batch uploads in chunks of 10 rows
                    const batchSize = 10;
                    let localSuccess = 0;
                    let localDuplicates = 0;
                    let localFailed = 0;
                    const localErrors = [];

                    for (let i = 0; i < totalRows; i += batchSize) {
                        const batch = rows.slice(i, i + batchSize);
                        try {
                            const res = await api.post(`crm/campaigns/${uploadCampaignId}/bulk_upload_batch/`, {
                                rows: batch,
                                program_id: uploadProgramId
                            });

                            const batchResults = res.data.results || [];
                            batchResults.forEach((item, index) => {
                                if (item.is_duplicate || item.status === 'DUPLICATE') {
                                    localDuplicates++;
                                } else if (item.status === 'SUCCESS') {
                                    localSuccess++;
                                } else {
                                    localFailed++;
                                    localErrors.push({
                                        rowNumber: i + index + 1,
                                        name: item.name || 'Unknown',
                                        error: item.message || 'Unknown validation error'
                                    });
                                }
                            });
                        } catch (err) {
                            localFailed += batch.length;
                            batch.forEach((row, index) => {
                                localErrors.push({
                                    rowNumber: i + index + 1,
                                    name: row.Name || row.first_name || 'Row ' + (i + index + 1),
                                    error: err.response?.data?.error || err.message || 'Batch network request failed'
                                });
                            });
                        }

                        // Update live progress in state
                        setUploadStats(prev => ({
                            ...prev,
                            processed: Math.min(i + batch.length, totalRows),
                            success: localSuccess,
                            duplicates: localDuplicates,
                            failed: localFailed,
                            errors: [...localErrors]
                        }));
                    }

                    setIsUploading(false);
                    // Refresh dashboard stats or active campaigns/leads view
                    if (activeTab === 'dashboard') fetchDashboardData();
                    if (activeTab === 'leads' || activeTab === 'assigned') {
                        fetchLeads();
                        fetchAssignedStats();
                    }
                    fetchCampaigns();
                },
                error: (parseError) => {
                    console.error('Error parsing CSV:', parseError);
                    alert('Failed to parse CSV file: ' + parseError.message);
                    setIsUploading(false);
                }
            });
        });
    };

    // ---- Add Lead Manually ----
    const loadManualLeadOptions = async (section) => {
        setManualOptionsLoading(true);
        setManualError('');
        try {
            const url = section
                ? `crm/campaigns/add_lead_options/?lead_section=${encodeURIComponent(section)}`
                : 'crm/campaigns/add_lead_options/';
            const res = await api.get(url, { skipForbidden: true });
            setManualOptions(res.data);
            return res.data;
        } catch (error) {
            setManualError(error.response?.data?.error || error.response?.data?.section || 'Could not load the form options.');
            return null;
        } finally {
            setManualOptionsLoading(false);
        }
    };

    const applyManualSection = async (section) => {
        // Changing the section clears the campaign and the BDE
        setManualLead(prev => ({ ...prev, section, campaign_id: '', assigned_to: '' }));
        if (!section) {
            setManualOptions(prev => (prev ? { ...prev, campaigns: [], bdes: [], default_campaign_id: null } : prev));
            return;
        }
        const data = await loadManualLeadOptions(section);
        if (data?.default_campaign_id) {
            setManualLead(prev => (prev.section === section ? { ...prev, campaign_id: String(data.default_campaign_id) } : prev));
        }
    };

    const openManualLeadModal = async () => {
        setManualLead(EMPTY_MANUAL_LEAD);
        setManualResult(null);
        setManualError('');
        setManualDuplicate(null);
        setManualCcWarning(null);
        setManualOptions(null);
        setIsManualLeadOpen(true);
        const data = await loadManualLeadOptions('');
        if (data?.locked_section) {
            await applyManualSection(data.locked_section);
        }
    };

    const closeManualLeadModal = () => {
        setIsManualLeadOpen(false);
        setManualResult(null);
        setManualError('');
        setManualDuplicate(null);
        setManualCcWarning(null);
    };

    const selectedManualCampaign = (manualOptions?.campaigns || []).find(c => String(c.id) === String(manualLead.campaign_id));

    // Phone starts with the selected country code (e.g. +44 and "44 7911..."): warn, never change the number.
    // Skipped for +91, which already needs exactly 10 digits. Mirrors the backend: digits only, leading 0s dropped.
    const manualCountryCodeWarning = () => {
        const cc = (manualLead.country_code || '').replace(/[^\d]/g, '');
        if (!cc || cc === '91') return null;
        const national = (manualLead.phone || '').replace(/\D/g, '').replace(/^0+/, '');
        if (!national.startsWith(cc)) return null;
        return { fullNumber: `+${cc}${national}`, cc };
    };

    const handleManualLeadSave = async (e, { skipCountryCodeCheck = false } = {}) => {
        if (e) e.preventDefault();
        setManualError('');
        setManualDuplicate(null);
        if (!manualLead.section || !manualLead.campaign_id || !manualLead.first_name.trim() || !manualLead.country_code.trim() || !manualLead.phone.trim() || !manualLead.assigned_to) {
            setManualError('Please fill in all required fields (*).');
            return;
        }
        if (!skipCountryCodeCheck) {
            const warning = manualCountryCodeWarning();
            if (warning) {
                setManualCcWarning(warning);
                return;
            }
        }
        setManualCcWarning(null);
        setManualSaving(true);
        try {
            const { campaign_id, ...body } = manualLead;
            const res = await api.post(`crm/campaigns/${campaign_id}/add_lead/`, body, { skipForbidden: true });
            setManualResult(res.data);
            fetchLeads();
            fetchAssignedStats();
        } catch (error) {
            const data = error.response?.data;
            if (error.response?.status === 409 && data) {
                // Typed values stay in the form so the user can correct them
                setManualDuplicate(data);
            } else if (data && typeof data === 'object') {
                const first = data.error || data.detail || Object.values(data).flat()[0];
                setManualError(typeof first === 'string' ? first : 'Failed to add the lead.');
            } else {
                setManualError('Failed to add the lead.');
            }
        } finally {
            setManualSaving(false);
        }
    };

    // Opens the existing lead's detail view above this popup (the popup and its values stay as they are).
    // GET students/{id}/ is checked by the backend again; the button is only shown when can_view is true.
    const viewExistingLead = async (leadId) => {
        try {
            const res = await api.get(`students/${leadId}/`, { skipForbidden: true });
            if (onLeadClick) onLeadClick(res.data);
        } catch {
            setManualError('You cannot open this lead.');
        }
    };

    const handleBulkAssign = async () => {
        if (selectedLeads.length === 0) return alert('Select at least one lead.');
        if (!assignSalesUserId) return alert('Select a sales user to assign to.');
        
        setIsAssigning(true);
        try {
            const res = await api.post('crm/leads/bulk_assign/', {
                lead_ids: selectedLeads,
                sales_user_id: assignSalesUserId
            });
            alert(res.data.message || 'Leads assigned successfully!');
            setSelectedLeads([]);
            fetchLeads(); // Refresh table
        } catch(error) {
            console.error('Error bulk assigning:', error);
            alert('Failed to assign leads.');
        } finally {
            setIsAssigning(false);
        }
    };

    const handleCreateLeadTask = async () => {
        if (creatingTask) return;
        if (!taskName.trim()) {
            setTaskError('Task name is required.');
            return;
        }
        if (!taskAssignee) {
            setTaskError('Please select a BDE executive.');
            return;
        }
        if (selectedLeads.length === 0) {
            setTaskError('At least one lead must be selected.');
            return;
        }

        setCreatingTask(true);
        setTaskError('');
        try {
            const url = '/crm/lead-tasks/';
            const payload = {
                title: taskName.trim(),
                assigned_to: taskAssignee,
                lead_ids: selectedLeads
            };
            const wantsTransfer = canTransferOwnership && transferOwnership;
            if (wantsTransfer) {
                // Dry run + confirm with the breakdown; cancelling keeps the modal open with its data
                if (!(await confirmOwnershipTransfer(url, payload))) return;
                payload.transfer_ownership = true;
            }
            const res = await api.post(url, payload);
            const moved = res.data?.transfer_result?.total;
            alert(`Task "${taskName.trim()}" with ${selectedLeads.length} lead(s) created and assigned successfully.${typeof moved === 'number' ? ` ${moved} lead(s) moved to the new owner.` : ''}`);
            setSelectedLeads([]);
            setShowAssignTaskModal(false);
            setTaskName('');
            setTaskAssignee('');
            setTransferOwnership(false);
            if (wantsTransfer) {
                // The "Assigned To" column and the KPI / agent counts change with the owners
                fetchLeads();
                fetchAssignedStats();
            }
        } catch (error) {
            console.error('Failed to create task:', error);
            setTaskError(error.response?.data?.error || 'Failed to create task. Please try again.');
        } finally {
            setCreatingTask(false);
        }
    };

    const toggleLeadSelection = (id) => {
        setSelectedLeads(prev => 
            prev.includes(id) ? prev.filter(leadId => leadId !== id) : [...prev, id]
        );
    };
    const selectAllLeads = (e) => {
        if (e.target.checked) {
            // Only select leads that are not duplicates
            setSelectedLeads(leads.filter(l => (l.lead_status || '').toUpperCase() !== 'DUPLICATE').map(l => l.id));
        } else {
            setSelectedLeads([]);
        }
    };

    const filteredCampaigns = campaigns.filter(c => {
        const matchesSearch =
            (c.name || '').toLowerCase().includes(searchTerm.toLowerCase()) ||
            (c.platform || '').toLowerCase().includes(searchTerm.toLowerCase());
        const matchesSection = !campaignSectionFilter ||
            (c.section || '').toUpperCase() === campaignSectionFilter.toUpperCase();
        return matchesSearch && matchesSection;
    });

    const sectionFilteredCampaigns = selectedSectionFilter
        ? campaigns.filter(c => (c.section || '').toUpperCase() === selectedSectionFilter.toUpperCase())
        : campaigns;

    const popupSectionFilteredCampaigns = popupSection
        ? campaigns.filter(c => (c.section || '').toUpperCase() === popupSection.toUpperCase())
        : campaigns;
    
    const filteredLeads = leads;

    const sortedLeads = [...filteredLeads].sort((a, b) => {
        const timeA = a.created_at ? new Date(a.created_at).getTime() : 0;
        const timeB = b.created_at ? new Date(b.created_at).getTime() : 0;
        if (timeA === timeB || isNaN(timeA) || isNaN(timeB)) {
            return sortOrder === 'asc' ? a.id - b.id : b.id - a.id;
        }
        return sortOrder === 'asc' ? timeA - timeB : timeB - timeA;
    });

    const getAssigneeDisplayName = () => {
        if (selectedAssigneeFilter === 'unassigned') return 'Unassigned Leads';
        if (!selectedAssigneeFilter) return activeTab === 'assigned' ? 'All Assigned Reps' : 'All Sales Reps';
        const found = salesUsers.find(u => u.id.toString() === selectedAssigneeFilter.toString());
        if (found) {
            return found.name || (found.first_name ? `${found.first_name} ${found.last_name || ''}`.trim() : found.username || `User #${found.id}`);
        }
        return `User #${selectedAssigneeFilter}`;
    };

    const statusCounts = leads.reduce((acc, lead) => {
        const statusName = lead.lead_status_display ||
            (lead.lead_stage_id != null ? pipelineStages[lead.lead_stage_id] : null) ||
            pipelineStages[lead.lead_status] ||
            lead.lead_status ||
            'NEW LEAD';
        acc[statusName] = (acc[statusName] || 0) + 1;
        return acc;
    }, {});

    const handleExportCSV = async () => {
        try {
            const params = new URLSearchParams();
            if (activeTab === 'leads') params.append('campaign_only', 'true');
            if (activeTab === 'assigned' && !selectedAssigneeFilter) params.append('assigned_to', 'assigned');
            if (selectedAssigneeFilter) params.append('assigned_to', selectedAssigneeFilter);
            if (leadsStartDate) params.append('start_date', leadsStartDate);
            if (leadsEndDate) params.append('end_date', leadsEndDate);
            if (selectedStageFilter) params.append('lead_status', selectedStageFilter);
            if (selectedSectionFilter) params.append('sales_section', selectedSectionFilter);
            if (selectedCampaignFilter) params.append('campaign_id', selectedCampaignFilter);
            if (searchTerm) params.append('search', searchTerm);

            const res = await api.get(`students/export_leads_csv/?${params.toString()}`, {
                responseType: 'blob',
            });

            const url = URL.createObjectURL(new Blob([res.data], { type: 'text/csv;charset=utf-8;' }));
            const link = document.createElement('a');
            link.setAttribute('href', url);
            const campaignLabel = selectedCampaignFilter
                ? (campaigns.find(c => c.id.toString() === selectedCampaignFilter.toString())?.name || 'Campaign')
                : 'All';
            const today = new Date().toLocaleDateString('en-GB').replace(/\//g, '-');
            link.setAttribute('download', `Leads_${campaignLabel}_${today}.csv`);
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        } catch (error) {
            console.error('Export failed:', error);
            alert('Export failed. Please try again.');
        }
    };

    const handleEditLeadClick = (lead) => {
        setEditingLead(lead);
        setEditingLeadInitialStatus('');
        let initialStatus = lead.lead_status || '';
        if (lead.lead_stage_id != null && pipelineStages[lead.lead_stage_id]) {
            initialStatus = String(lead.lead_stage_id);
        } else if (initialStatus && !pipelineStages[initialStatus]) {
            const norm = String(initialStatus).trim().toLowerCase().replace(/[\s_-]+/g, '');
            const matchedEntry = Object.entries(pipelineStages).find(
                ([, name]) => String(name || '').trim().toLowerCase().replace(/[\s_-]+/g, '') === norm
            );
            if (matchedEntry) {
                initialStatus = String(matchedEntry[0]);
            }
        }
        setLeadFormData({
            first_name: lead.first_name || '',
            last_name: lead.last_name || '',
            email: lead.email || '',
            mobile: lead.mobile || '',
            lead_status: initialStatus
        });
        setEditingLeadInitialStatus(String(initialStatus || ''));
    };

    const handleSaveLead = async (e) => {
        e.preventDefault();
        setIsSavingLead(true);
        try {
            if (isWorkingAccessLeadEdit) {
                // Working access: send only the status, and only when it changed (the server rejects other fields)
                const newStatus = String(leadFormData.lead_status || '').trim();
                if (!newStatus || newStatus === editingLeadInitialStatus) {
                    setEditingLead(null);
                    return;
                }
                await api.patch(`students/${editingLead.id}/`, { lead_status: newStatus });
                fetchLeads(); // Refresh leads
                setEditingLead(null);
                return;
            }
            const payload = { ...leadFormData };
            if (!payload.lead_status || !String(payload.lead_status).trim()) {
                delete payload.lead_status;
            }
            await api.patch(`students/${editingLead.id}/`, payload);
            fetchLeads(); // Refresh leads
            setEditingLead(null);
        } catch (error) {
            console.error('Error saving lead:', error);
            alert(error.response?.data?.detail || 'Failed to save lead details.');
        } finally {
            setIsSavingLead(false);
        }
    };

    const renderDashboard = () => {
        if (dashboardLoading) return <div className="text-center py-10">Loading Dashboard...</div>;
        if (!dashboardData) return null;

        const { summary, chart_data, sales_report } = dashboardData;

        return (
            <div className="space-y-6">
                {/* Date Filter */}
                <div className="bg-white p-4 rounded-2xl shadow-sm border border-slate-100 flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <h3 className="font-semibold text-slate-800 flex items-center gap-2">
                        <Calendar className="w-5 h-5 text-indigo-500" />
                        Dashboard Date Filter
                    </h3>
                    <div className="flex items-center gap-3">
                        <input 
                            type="date" 
                            className="text-sm bg-slate-50 border border-slate-200 rounded-lg px-3 py-1.5 focus:ring-2 focus:ring-indigo-500/30 outline-none"
                            value={dashboardStartDate}
                            onChange={(e) => setDashboardStartDate(e.target.value)}
                        />
                        <span className="text-slate-400">to</span>
                        <input 
                            type="date" 
                            className="text-sm bg-slate-50 border border-slate-200 rounded-lg px-3 py-1.5 focus:ring-2 focus:ring-indigo-500/30 outline-none"
                            value={dashboardEndDate}
                            onChange={(e) => setDashboardEndDate(e.target.value)}
                        />
                        <button 
                            onClick={fetchDashboardData}
                            className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-medium rounded-lg transition-colors shadow-sm"
                        >
                            Apply Filter
                        </button>
                        {(dashboardStartDate || dashboardEndDate) && (
                            <button 
                                onClick={() => {
                                    setDashboardStartDate('');
                                    setDashboardEndDate('');
                                    fetchDashboardData('', '');
                                }}
                                className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-600 text-sm font-medium rounded-lg transition-colors"
                            >
                                Clear
                            </button>
                        )}
                    </div>
                </div>

                {/* Stats Cards */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                    <div className="bg-white p-6 rounded-2xl shadow-sm border border-slate-100 flex items-center justify-between">
                        <div>
                            <p className="text-sm text-slate-500 font-medium mb-1">Total Ad Spend</p>
                            <h3 className="text-2xl font-bold text-slate-800">₹{parseFloat(summary.total_spend || 0).toLocaleString()}</h3>
                        </div>
                        <div className="w-12 h-12 bg-green-50 text-green-600 rounded-full flex items-center justify-center">
                            <DollarSign className="w-6 h-6" />
                        </div>
                    </div>
                    <div className="bg-white p-6 rounded-2xl shadow-sm border border-slate-100 flex items-center justify-between">
                        <div>
                            <p className="text-sm text-slate-500 font-medium mb-1">Total Leads Generated</p>
                            <h3 className="text-2xl font-bold text-slate-800">{summary.total_leads}</h3>
                        </div>
                        <div className="w-12 h-12 bg-blue-50 text-blue-600 rounded-full flex items-center justify-center">
                            <Users className="w-6 h-6" />
                        </div>
                    </div>
                    <div className="bg-white p-6 rounded-2xl shadow-sm border border-slate-100 flex items-center justify-between">
                        <div>
                            <p className="text-sm text-slate-500 font-medium mb-1">Total Converted</p>
                            <h3 className="text-2xl font-bold text-slate-800">{summary.total_converted}</h3>
                        </div>
                        <div className="w-12 h-12 bg-indigo-50 text-indigo-600 rounded-full flex items-center justify-center">
                            <TrendingUp className="w-6 h-6" />
                        </div>
                    </div>
                </div>

                {/* Charts */}
                <div className="bg-white p-6 rounded-2xl shadow-sm border border-slate-100">
                    <h3 className="text-lg font-bold text-slate-800 mb-6">Leads Generated (Last 30 Days)</h3>
                    <div className="h-80">
                        <ResponsiveContainer width="100%" height="100%">
                            <LineChart data={chart_data} margin={{ top: 5, right: 20, bottom: 5, left: 0 }}>
                                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#f1f5f9" />
                                <XAxis dataKey="date" stroke="#94a3b8" fontSize={12} tickLine={false} axisLine={false} />
                                <YAxis stroke="#94a3b8" fontSize={12} tickLine={false} axisLine={false} />
                                <RechartsTooltip 
                                    contentStyle={{ borderRadius: '8px', border: 'none', boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.1)' }}
                                />
                                <Line type="monotone" dataKey="leads" stroke="#4f46e5" strokeWidth={3} dot={{ r: 4, fill: '#4f46e5', strokeWidth: 2, stroke: '#fff' }} activeDot={{ r: 6 }} />
                            </LineChart>
                        </ResponsiveContainer>
                    </div>
                </div>

                {/* Sales Team Report */}
                <div className="bg-white rounded-2xl shadow-sm border border-slate-100 overflow-hidden">
                    <div className="p-6 border-b border-slate-100">
                        <h3 className="text-lg font-bold text-slate-800">Sales Team Conversion Report</h3>
                        <p className="text-sm text-slate-500">Track individual sales performance based on assigned leads.</p>
                    </div>
                    <div className="overflow-x-auto">
                        <table className="w-full text-left border-collapse">
                            <thead>
                                <tr className="bg-slate-50 text-slate-500 text-xs uppercase tracking-wider">
                                    <th className="px-6 py-4 font-semibold">Sales Representative</th>
                                    <th className="px-6 py-4 font-semibold text-center">Assigned Leads</th>
                                    <th className="px-6 py-4 font-semibold text-center">Contacted</th>
                                    <th className="px-6 py-4 font-semibold text-center">Total Talk Time</th>
                                    <th className="px-6 py-4 font-semibold text-center">Converted</th>
                                    <th className="px-6 py-4 font-semibold text-right">Conversion Rate</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                                {sales_report.map((rep) => (
                                    <tr key={rep.id} className="hover:bg-slate-50/50 transition-colors">
                                        <td className="px-6 py-4 whitespace-nowrap font-medium text-slate-800">
                                            {rep.name}
                                        </td>
                                        <td className="px-6 py-4 whitespace-nowrap text-center text-slate-600">
                                            {rep.assigned}
                                        </td>
                                        <td className="px-6 py-4 whitespace-nowrap text-center text-slate-600">
                                            {rep.contacted}
                                        </td>
                                        <td className="px-6 py-4 whitespace-nowrap text-center font-bold text-indigo-700">
                                            <span className="inline-flex items-center gap-1 bg-indigo-50 text-indigo-700 px-2.5 py-1 rounded-lg text-xs border border-indigo-100">
                                                {rep.formatted_call_duration || '0s'}
                                            </span>
                                        </td>
                                        <td className="px-6 py-4 whitespace-nowrap text-center font-medium text-green-600">
                                            {rep.converted}
                                        </td>
                                        <td className="px-6 py-4 whitespace-nowrap text-right font-bold text-indigo-600">
                                            {rep.conversion_rate}%
                                        </td>
                                    </tr>
                                ))}
                                {sales_report.length === 0 && (
                                    <tr><td colSpan="6" className="px-6 py-8 text-center text-slate-500">No sales team data available</td></tr>
                                )}
                            </tbody>
                        </table>
                    </div>
                </div>
            </div>
        );
    };

    const renderCampaigns = () => {
        return (
            <div className="space-y-6">
                {/* Search & Actions */}
                <div className="bg-white p-4 rounded-2xl shadow-sm border border-slate-100 flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 w-full md:w-auto flex-1 max-w-xl">
                        <div className="relative flex-1">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 w-5 h-5" />
                            <input
                                type="text"
                                placeholder="Search campaigns..."
                                value={searchTerm}
                                onChange={(e) => setSearchTerm(e.target.value)}
                                className="w-full pl-10 pr-4 py-2.5 bg-slate-50 border-none rounded-xl focus:ring-2 focus:ring-indigo-500/20 text-sm"
                            />
                        </div>
                        <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 focus-within:ring-2 focus-within:ring-indigo-500/20">
                            <span className="text-xs font-semibold text-slate-500 whitespace-nowrap">Section:</span>
                            <select
                                value={campaignSectionFilter}
                                onChange={(e) => setCampaignSectionFilter(e.target.value)}
                                className="bg-transparent text-sm font-semibold text-indigo-700 outline-none cursor-pointer"
                            >
                                <option value="" className="text-slate-900 bg-white">All Sections</option>
                                <option value="REGULAR" className="text-slate-900 bg-white">Regular</option>
                                <option value="CAREER_ACADEMY" className="text-slate-900 bg-white">Career Academy</option>
                            </select>
                        </div>
                    </div>
                    <div className="flex items-center gap-3">
                        <button
                            onClick={() => { fetchWebhooks(); setIsWebhooksModalOpen(true); }}
                            className="flex items-center gap-2 px-4 py-2.5 text-sm font-medium text-slate-700 bg-white border border-slate-200 rounded-xl hover:bg-slate-50 transition-colors"
                        >
                            <Link className="w-4 h-4" />
                            Webhooks API
                        </button>
                        <button
                            onClick={() => setIsUploadModalOpen(true)}
                            className="flex items-center gap-2 px-4 py-2.5 text-sm font-medium text-teal-700 bg-teal-50 border border-teal-100 rounded-xl hover:bg-teal-100 transition-colors"
                        >
                            <Upload className="w-4 h-4" />
                            Bulk Upload
                        </button>
                        <button
                            onClick={() => { setEditingCampaign(null); setIsCreateModalOpen(true); }}
                            className="flex items-center gap-2 px-4 py-2.5 text-sm font-medium text-white bg-indigo-600 rounded-xl hover:bg-indigo-700 transition-colors shadow-sm shadow-indigo-200"
                        >
                            <Plus className="w-4 h-4" />
                            New Campaign
                        </button>
                    </div>
                </div>

                {/* Campaigns Grid */}
                {loading ? (
                    <div className="flex justify-center items-center py-20">
                        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-indigo-600"></div>
                    </div>
                ) : filteredCampaigns.length === 0 ? (
                    <div className="text-center py-20 bg-white rounded-2xl shadow-sm border border-slate-100">
                        <BarChart className="w-12 h-12 text-slate-300 mx-auto mb-3" />
                        <h3 className="text-lg font-medium text-slate-800">No campaigns found</h3>
                        <p className="text-slate-500 mt-1">Create your first marketing campaign to get started.</p>
                    </div>
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                        {filteredCampaigns.map((campaign) => (
                            <motion.div
                                initial={{ opacity: 0, y: 20 }}
                                animate={{ opacity: 1, y: 0 }}
                                key={campaign.id}
                                className="bg-white rounded-2xl p-6 shadow-sm border border-slate-100 hover:shadow-md transition-all group"
                            >
                                <div className="flex justify-between items-start mb-4">
                                    <div>
                                        <span className="text-xs font-bold text-indigo-600 uppercase tracking-wider">{campaign.platform}</span>
                                        <h3 className="text-lg font-bold text-slate-800 mt-1">{campaign.name}</h3>
                                    </div>
                                    <div className="flex items-center gap-2">
                                        <span className={`px-2.5 py-1 text-[10px] font-bold rounded-md uppercase tracking-wide ${
                                            campaign.status === 'ACTIVE' ? 'bg-green-100 text-green-700' : 
                                            campaign.status === 'PAUSED' ? 'bg-amber-100 text-amber-700' : 
                                            'bg-slate-100 text-slate-700'
                                        }`}>
                                            {campaign.status}
                                        </span>
                                        {campaign.meta_auto_import && (
                                            <span className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-bold bg-blue-600 text-white rounded-md" title="Meta Lead Ads Auto-Import Active">
                                                <svg className="w-2.5 h-2.5" fill="currentColor" viewBox="0 0 24 24"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"/></svg>
                                                META
                                            </span>
                                        )}
                                        <button 
                                            onClick={() => {
                                                setEditingCampaign(campaign);
                                                setFormData({
                                                    name: campaign.name, platform: campaign.platform, status: campaign.status,
                                                    budget: campaign.budget, start_date: campaign.start_date || '', end_date: campaign.end_date || '',
                                                    description: campaign.description || '', section: campaign.section || 'BOTH',
                                                    // Meta fields
                                                    meta_page_id: campaign.meta_page_id || '',
                                                    meta_form_id: campaign.meta_form_id || '',
                                                    meta_ad_id: campaign.meta_ad_id || '',
                                                    meta_pixel_id: campaign.meta_pixel_id || '',
                                                    meta_access_token: campaign.meta_access_token || '',
                                                    meta_auto_import: campaign.meta_auto_import || false,
                                                    // Google Sheets
                                                    google_spreadsheet_id: campaign.google_spreadsheet_id || '',
                                                    google_sheet_name: campaign.google_sheet_name || '',
                                                    google_auto_sync: campaign.google_auto_sync || false,
                                                    auto_assign_to: campaign.auto_assign_to || []
                                                });
                                                setIsCreateModalOpen(true);
                                            }}
                                            className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg transition-colors border border-slate-100 hover:border-indigo-100 shadow-2xs mr-1.5"
                                        >
                                            <Edit2 className="w-4 h-4" />
                                        </button>
                                        <button 
                                            onClick={() => fetchCampaignReport(campaign.id)}
                                            className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg transition-colors border border-slate-100 hover:border-indigo-100 shadow-2xs"
                                            title="View Report"
                                        >
                                            <BarChart className="w-4 h-4" />
                                        </button>
                                    </div>
                                </div>
                                <div className="grid grid-cols-2 gap-4 py-4 border-y border-slate-100 mb-4">
                                    <div>
                                        <div className="flex items-center gap-1.5 text-slate-500 mb-1">
                                            <Users className="w-3.5 h-3.5" />
                                            <span className="text-xs">Leads Generated</span>
                                        </div>
                                        <p className="font-semibold text-slate-800">{campaign.lead_count || 0}</p>
                                    </div>
                                    <div>
                                        <div className="flex items-center gap-1.5 text-slate-500 mb-1">
                                            <DollarSign className="w-3.5 h-3.5" />
                                            <span className="text-xs">Cost Per Lead</span>
                                        </div>
                                        <p className="font-semibold text-emerald-600">
                                            ₹{campaign.lead_count > 0 ? (campaign.budget / campaign.lead_count).toFixed(2) : '0.00'}
                                        </p>
                                    </div>
                                </div>
                                <div className="flex items-center justify-between text-xs text-slate-500 mb-3">
                                    <div className="flex items-center gap-1.5">
                                        <Calendar className="w-3.5 h-3.5" />
                                        <span>{new Date(campaign.created_at).toLocaleDateString()}</span>
                                    </div>
                                    <span>Budget: ₹{parseFloat(campaign.budget).toLocaleString()}</span>
                                </div>

                                {/* Campaign Webhook URL copy link section */}
                                {campaign.webhook_url && (
                                    <div className="mt-3 pt-3 border-t border-slate-50 flex items-center justify-between bg-slate-50/50 p-2 rounded-xl border border-slate-100">
                                        <div className="truncate pr-2">
                                            <span className="block text-[9px] font-bold uppercase tracking-wider text-slate-400">Google Sheet API URL</span>
                                            <span className="text-[10px] font-mono text-slate-600 truncate block">{campaign.webhook_url}</span>
                                        </div>
                                        <button 
                                            onClick={() => {
                                                navigator.clipboard.writeText(campaign.webhook_url);
                                                alert("Campaign Webhook URL copied! Paste this into your Google Sheet settings.");
                                            }}
                                            className="px-2 py-1 text-[10px] font-semibold bg-indigo-50 hover:bg-indigo-100 text-indigo-700 rounded-lg border border-indigo-100 transition-colors whitespace-nowrap"
                                            title="Copy URL to Clipboard"
                                        >
                                            Copy URL
                                        </button>
                                    </div>
                                )}
                            </motion.div>
                        ))}
                    </div>
                )}
            </div>
        );
    };

    const renderLeadsTable = () => {
        return (
            <div className="space-y-6">
                {/* Assigned Leads Performance Dashboard (Shown when Assigned Leads tab is active) */}
                {activeTab === 'assigned' && (
                    <div className="space-y-5">
                        {/* KPI Summary Cards */}
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                            {/* Total Assigned */}
                            <div 
                                onClick={() => openPopup('assigned')}
                                className="bg-white p-4.5 rounded-2xl border border-slate-100 shadow-sm flex items-center justify-between cursor-pointer hover:border-blue-300 hover:shadow-md hover:scale-[1.01] active:scale-[0.99] transition-all p-5"
                            >
                                <div>
                                    <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">Total Assigned Leads</p>
                                    <h3 className="text-xl font-bold text-slate-900 mt-1">{assignedStats?.assigned_leads || 0}</h3>
                                    <p className="text-[10px] text-blue-600 font-medium mt-0.5">Assigned to sales reps</p>
                                </div>
                                <div className="w-10 h-10 bg-blue-50 text-blue-600 rounded-xl flex items-center justify-center font-bold">
                                    <Users className="w-5 h-5" />
                                </div>
                            </div>

                            {/* Contacted Leads */}
                            <div 
                                onClick={() => openPopup('contacted')}
                                className="bg-white p-4.5 rounded-2xl border border-slate-100 shadow-sm flex items-center justify-between cursor-pointer hover:border-emerald-300 hover:shadow-md hover:scale-[1.01] active:scale-[0.99] transition-all p-5"
                            >
                                <div>
                                    <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">Contacted Leads</p>
                                    <h3 className="text-xl font-bold text-emerald-600 mt-1">{assignedStats?.contacted_leads || 0}</h3>
                                    <p className="text-[10px] text-emerald-600 font-medium mt-0.5">
                                        {assignedStats?.assigned_leads > 0 
                                            ? `${Math.round((assignedStats.contacted_leads / assignedStats.assigned_leads) * 100)}% Contacted` 
                                            : '0% Contacted'}
                                    </p>
                                </div>
                                <div className="w-10 h-10 bg-emerald-50 text-emerald-600 rounded-xl flex items-center justify-center font-bold">
                                    <Phone className="w-5 h-5" />
                                </div>
                            </div>

                            {/* Total Call Duration / Talk Time */}
                            <div 
                                onClick={() => openPopup('talk_time')}
                                className="bg-white p-4.5 rounded-2xl border border-indigo-100 bg-gradient-to-br from-indigo-50/30 to-white shadow-sm flex items-center justify-between cursor-pointer hover:border-indigo-300 hover:shadow-md hover:scale-[1.01] active:scale-[0.99] transition-all p-5"
                            >
                                <div>
                                    <p className="text-[11px] font-semibold text-indigo-900 uppercase tracking-wider">Total Talk Time</p>
                                    <h3 className="text-xl font-bold text-indigo-700 mt-1">{assignedStats?.formatted_total_call_duration || '0s'}</h3>
                                    <p className="text-[10px] text-indigo-600 font-medium mt-0.5">Calls logged by team</p>
                                </div>
                                <div className="w-10 h-10 bg-indigo-100 text-indigo-700 rounded-xl flex items-center justify-center font-bold shadow-xs">
                                    <Clock className="w-5 h-5" />
                                </div>
                            </div>

                            {/* Converted */}
                            <div 
                                onClick={() => openPopup('converted')}
                                className="bg-white p-4.5 rounded-2xl border border-slate-100 shadow-sm flex items-center justify-between cursor-pointer hover:border-purple-300 hover:shadow-md hover:scale-[1.01] active:scale-[0.99] transition-all p-5"
                            >
                                <div>
                                    <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">Converted / Enrolled</p>
                                    <h3 className="text-xl font-bold text-purple-600 mt-1">{assignedStats?.converted_leads || 0}</h3>
                                    <p className="text-[10px] text-purple-600 font-medium mt-0.5">Successfully enrolled</p>
                                </div>
                                <div className="w-10 h-10 bg-purple-50 text-purple-600 rounded-xl flex items-center justify-center font-bold">
                                    <CheckCircle className="w-5 h-5" />
                                </div>
                            </div>
                        </div>

                        {/* Dynamic Pipeline Stages Breakdown Cards */}
                        {assignedStats?.pipeline_stages?.length > 0 && (
                            <div className="bg-white p-5 rounded-2xl border border-slate-100 shadow-sm">
                                <div className="flex items-center justify-between mb-3">
                                    <div>
                                        <h3 className="font-bold text-slate-900 text-sm uppercase tracking-wider">Dynamic Pipeline Stages Breakdown</h3>
                                        <p className="text-xs text-slate-500 mt-0.5">Real-time distribution of leads across all dynamic pipeline stages (click any stage to filter).</p>
                                    </div>
                                    {selectedStageFilter && (
                                        <button 
                                            onClick={() => { setSelectedStageFilter(''); setCurrentPage(1); }}
                                            className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 bg-indigo-50 hover:bg-indigo-100 px-3 py-1 rounded-lg transition-colors"
                                        >
                                            Show All Stages
                                        </button>
                                    )}
                                </div>
                                
                                <div className="space-y-4">
                                    {(() => {
                                        const sortedStages = [...assignedStats.pipeline_stages].sort((a, b) => b.count - a.count);
                                        const displayedStages = showAllPipelineStages ? sortedStages : sortedStages.slice(0, 12);
                                        const totalStageLeads = assignedStats.pipeline_stages.reduce((sum, s) => sum + (s.count || 0), 0) || 0;
                                        
                                        return (
                                            <>
                                                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 lg:grid-cols-6 gap-3">
                                                    {displayedStages.map((stage) => {
                                                        const isSelected = selectedStageFilter === stage.id;
                                                        return (
                                                            <div 
                                                                key={stage.id}
                                                                onClick={() => {
                                                                    if (isSelected) setSelectedStageFilter('');
                                                                    else setSelectedStageFilter(stage.id);
                                                                    setCurrentPage(1);
                                                                }}
                                                                className={`p-3.5 rounded-xl border text-center transition-all cursor-pointer ${
                                                                    isSelected 
                                                                        ? 'bg-indigo-600 text-white border-indigo-600 shadow-md ring-2 ring-indigo-300' 
                                                                        : 'bg-slate-50/80 text-slate-800 border-slate-200 hover:bg-white hover:border-indigo-300 hover:shadow-sm hover:scale-[1.01]'
                                                                }`}
                                                            >
                                                                <p className={`text-[11px] font-semibold truncate ${isSelected ? 'text-indigo-100' : 'text-slate-500'}`}>
                                                                    {stage.name}
                                                                </p>
                                                                <h4 className={`text-xl font-bold mt-0.5 ${isSelected ? 'text-white' : 'text-slate-900'}`}>
                                                                    {stage.count}
                                                                </h4>
                                                                <span className={`text-[9px] font-bold inline-block mt-1 px-2 py-0.5 rounded-full ${
                                                                    isSelected ? 'bg-white/20 text-white' : 'bg-indigo-100 text-indigo-700'
                                                                }`}>
                                                                    {totalStageLeads > 0 
                                                                        ? `${Math.round((stage.count / totalStageLeads) * 100)}%` 
                                                                        : '0%'}
                                                                </span>
                                                            </div>
                                                        );
                                                    })}
                                                </div>
                                                {sortedStages.length > 12 && (
                                                    <div className="flex justify-center pt-2">
                                                        <button 
                                                            onClick={() => setShowAllPipelineStages(!showAllPipelineStages)}
                                                            className="text-xs font-bold text-indigo-600 hover:text-indigo-800 hover:bg-indigo-100 bg-indigo-50 px-4 py-2 rounded-xl transition-all border border-indigo-100/50 shadow-2xs hover:shadow-xs active:scale-[0.98]"
                                                        >
                                                            {showAllPipelineStages ? 'Show Less Stages' : `Show All Stages (${sortedStages.length})`}
                                                        </button>
                                                    </div>
                                                )}
                                            </>
                                        );
                                    })()}
                                </div>
                            </div>
                        )}

                        {/* Agent Activity & Contact Progress Breakdown */}
                        {assignedStats?.leaderboard?.length > 0 && (
                            <div className="bg-white p-5 rounded-2xl border border-slate-100 shadow-sm">
                                <div className="flex items-center justify-between mb-3">
                                    <div>
                                        <h3 className="font-bold text-slate-900 text-sm uppercase tracking-wider">Agent Contact & Assignment Performance</h3>
                                        <p className="text-xs text-slate-500 mt-0.5">Overview of assigned leads and contact progress per sales representative (click any agent to filter).</p>
                                    </div>
                                    {selectedAssigneeFilter && (
                                        <button 
                                            onClick={() => setSelectedAssigneeFilter('')}
                                            className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 bg-indigo-50 hover:bg-indigo-100 px-3 py-1 rounded-lg transition-colors"
                                        >
                                            Show All Agents
                                        </button>
                                    )}
                                </div>

                                <div className="space-y-4">
                                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                                        {(() => {
                                            const sortedReps = [...assignedStats.leaderboard].sort((a, b) => b.assigned - a.assigned);
                                            const displayedReps = showAllAgents ? sortedReps : sortedReps.slice(0, 6);
                                            return displayedReps.map((rep) => {
                                                const denominator = Math.max(rep.assigned, rep.contacted, 1);
                                                const contactRate = Math.round((rep.contacted / denominator) * 100);
                                                const isSelected = selectedAssigneeFilter === rep.id.toString();
                                                return (
                                                    <div 
                                                        key={rep.id} 
                                                        onClick={() => {
                                                            if (isSelected) setSelectedAssigneeFilter('');
                                                            else setSelectedAssigneeFilter(rep.id.toString());
                                                            setCurrentPage(1);
                                                        }}
                                                        className={`p-3.5 rounded-xl border transition-all cursor-pointer ${
                                                            isSelected 
                                                                ? 'bg-indigo-50/90 border-indigo-400 ring-2 ring-indigo-500/20 shadow-sm' 
                                                                : 'bg-slate-50/70 border-slate-200 hover:border-indigo-300 hover:bg-white'
                                                        }`}
                                                    >
                                                        <div className="flex items-center justify-between mb-2">
                                                            <div className="flex items-center gap-2.5">
                                                                <div className="w-8 h-8 rounded-full bg-indigo-100 text-indigo-700 flex items-center justify-center font-bold text-xs">
                                                                    {rep.name?.[0] || 'A'}
                                                                </div>
                                                                <div>
                                                                    <h4 className="font-bold text-slate-900 text-xs">{rep.name}</h4>
                                                                    <p className="text-[10px] text-slate-500 font-medium">{rep.assigned} Assigned Leads</p>
                                                                </div>
                                                            </div>
                                                            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${contactRate >= 70 ? 'bg-emerald-100 text-emerald-700' : contactRate >= 40 ? 'bg-amber-100 text-amber-700' : 'bg-slate-200 text-slate-700'}`}>
                                                                {contactRate}% Contacted
                                                            </span>
                                                        </div>

                                                        <div className="space-y-1.5 mt-2">
                                                            <div className="flex items-center justify-between text-[11px] font-medium text-slate-600">
                                                                <span>Contacted: <strong className="text-emerald-700">{rep.contacted}</strong></span>
                                                                <span className="flex items-center gap-1 bg-indigo-50 text-indigo-700 px-2 py-0.5 rounded-md font-bold text-[10px] border border-indigo-100">
                                                                    {rep.formatted_call_duration || '0s'} ({rep.total_calls || 0} calls)
                                                                </span>
                                                            </div>
                                                            <div className="w-full h-1.5 bg-slate-200 rounded-full overflow-hidden">
                                                                <div 
                                                                    className="h-full bg-emerald-500 rounded-full transition-all duration-500" 
                                                                    style={{ width: `${contactRate}%` }}
                                                                />
                                                            </div>
                                                        </div>
                                                    </div>
                                                );
                                            });
                                        })()}
                                    </div>
                                    {assignedStats.leaderboard.length > 6 && (
                                        <div className="flex justify-center pt-2">
                                            <button 
                                                onClick={() => setShowAllAgents(!showAllAgents)}
                                                className="text-xs font-bold text-indigo-600 hover:text-indigo-800 hover:bg-indigo-100 bg-indigo-50 px-4 py-2 rounded-xl transition-all border border-indigo-100/50 shadow-2xs hover:shadow-xs active:scale-[0.98]"
                                            >
                                                {showAllAgents ? 'Show Less Agents' : `Show All Agents (${assignedStats.leaderboard.length})`}
                                            </button>
                                        </div>
                                    )}
                                </div>
                            </div>
                        )}
                    </div>
                )}

                {/* Active Selection Status & Date Breakdown Banner */}
                {(selectedAssigneeFilter || leadsStartDate || leadsEndDate || selectedStageFilter) && (
                    <div className="bg-white p-4.5 rounded-2xl shadow-sm border border-slate-200/80 space-y-3">
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-3">
                            <div className="flex items-center gap-2.5 flex-wrap">
                                <div className="w-8 h-8 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center font-bold text-xs border border-indigo-100">
                                    <Users className="w-4 h-4" />
                                </div>
                                <div>
                                    <div className="flex items-center gap-2 flex-wrap">
                                        <h4 className="font-bold text-slate-900 text-sm">
                                            {getAssigneeDisplayName()}
                                        </h4>
                                        {(leadsStartDate || leadsEndDate) && (
                                            <span className="text-xs bg-slate-100 text-slate-700 px-2.5 py-0.5 rounded-full font-medium border border-slate-200/60 flex items-center gap-1">
                                                <Calendar className="w-3 h-3 text-slate-400" />
                                                {leadsStartDate || 'Start'} → {leadsEndDate || 'Today'}
                                            </span>
                                        )}
                                    </div>
                                </div>
                            </div>

                            <div className="flex items-center gap-2 self-start sm:self-auto">
                                <div className="bg-indigo-50 border border-indigo-100 px-3 py-1 rounded-xl text-xs font-semibold text-indigo-900">
                                    {selectedAssigneeFilter === 'unassigned' ? 'Total Unassigned' : 'Total Matching'}: <strong className="text-indigo-600 text-sm ml-1">{totalLeadsCount}</strong> Leads
                                </div>
                                <button 
                                    onClick={() => { setLeadsStartDate(''); setLeadsEndDate(''); setSelectedAssigneeFilter(''); setSelectedStageFilter(''); setSelectedSectionFilter(''); setSelectedCampaignFilter(''); setSearchTerm(''); setCurrentPage(1); }}
                                    className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition-colors"
                                    title="Reset filters"
                                >
                                    <X className="w-4 h-4" />
                                </button>
                            </div>
                        </div>

                        {/* Status Breakdown Pills */}
                        <div className="pt-1">
                            <div className="flex items-center justify-between mb-2">
                                <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider">Status Breakdown</span>
                                {selectedStageFilter && (
                                    <button 
                                        onClick={() => setSelectedStageFilter('')}
                                        className="text-[11px] text-indigo-600 hover:underline font-semibold"
                                    >
                                        Show All Statuses
                                    </button>
                                )}
                            </div>

                            <div className="flex flex-wrap items-center gap-2">
                                {(assignedStats?.pipeline_stages?.length > 0 
                                    ? assignedStats.pipeline_stages 
                                    : Object.keys(statusCounts).map(name => ({ id: name, name, count: statusCounts[name] }))
                                ).map((st) => {
                                    const statusName = st.name;
                                    const count = st.count;
                                    const stageId = st.id;
                                    const isSelected = selectedStageFilter === stageId || selectedStageFilter === statusName;

                                    const sLower = statusName.toLowerCase();
                                    let badgeStyle = "bg-slate-100 text-slate-700 border-slate-200 hover:bg-slate-200";
                                    let countBg = "bg-slate-200 text-slate-800";

                                    if (sLower.includes('positive') || sLower.includes('enrolled') || sLower.includes('converted')) {
                                        badgeStyle = isSelected ? "bg-emerald-600 text-white border-emerald-600 shadow-sm" : "bg-emerald-50 text-emerald-800 border-emerald-200 hover:bg-emerald-100";
                                        countBg = isSelected ? "bg-white/20 text-white" : "bg-emerald-200/80 text-emerald-900";
                                    } else if (sLower.includes('follow') || sLower.includes('pending') || sLower.includes('trial')) {
                                        badgeStyle = isSelected ? "bg-amber-600 text-white border-amber-600 shadow-sm" : "bg-amber-50 text-amber-800 border-amber-200 hover:bg-amber-100";
                                        countBg = isSelected ? "bg-white/20 text-white" : "bg-amber-200/80 text-amber-900";
                                    } else if (sLower.includes('not answer') || sLower.includes('dropped') || sLower.includes('busy')) {
                                        badgeStyle = isSelected ? "bg-rose-600 text-white border-rose-600 shadow-sm" : "bg-rose-50 text-rose-800 border-rose-200 hover:bg-rose-100";
                                        countBg = isSelected ? "bg-white/20 text-white" : "bg-rose-200/80 text-rose-900";
                                    } else if (sLower.includes('new')) {
                                        badgeStyle = isSelected ? "bg-indigo-600 text-white border-indigo-600 shadow-sm" : "bg-indigo-50 text-indigo-800 border-indigo-200 hover:bg-indigo-100";
                                        countBg = isSelected ? "bg-white/20 text-white" : "bg-indigo-200/80 text-indigo-900";
                                    }

                                    return (
                                        <button
                                            key={stageId || statusName}
                                            onClick={() => {
                                                if (isSelected) setSelectedStageFilter('');
                                                else setSelectedStageFilter(stageId);
                                                setCurrentPage(1);
                                            }}
                                            className={`text-xs font-semibold px-3 py-1.5 rounded-xl border transition-all flex items-center gap-1.5 cursor-pointer ${badgeStyle} ${
                                                isSelected ? 'scale-105 shadow-sm font-bold ring-2 ring-indigo-500/20' : ''
                                            }`}
                                        >
                                            <span>{statusName}</span>
                                            <span className={`text-[10px] font-bold px-1.5 py-0.2 rounded-md ${countBg}`}>
                                                {count}
                                            </span>
                                        </button>
                                    );
                                })}
                            </div>
                        </div>
                    </div>
                )}

                 {/* Filter & Action Bar */}
                 <div className="bg-white p-4 rounded-2xl shadow-sm border border-slate-100 space-y-3">
                    {/* Row 1: Search & Filter Inputs */}
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex flex-wrap items-center gap-2.5 flex-1 min-w-[280px]">
                            {/* Search */}
                            <div className="relative flex-1 min-w-[180px] max-w-xs">
                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 w-4 h-4" />
                                <input
                                    type="text"
                                    placeholder="Search leads..."
                                    value={searchTerm}
                                    onChange={(e) => { setSearchTerm(e.target.value); setCurrentPage(1); }}
                                    className="w-full pl-9 pr-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 text-xs text-slate-800"
                                />
                            </div>
                            
                            {/* Assigned Person Filter */}
                            <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20">
                                <span className="text-xs font-semibold text-slate-500 whitespace-nowrap">Assigned To:</span>
                                <select 
                                    value={selectedAssigneeFilter}
                                    onChange={(e) => { setSelectedAssigneeFilter(e.target.value); setCurrentPage(1); }}
                                    className="bg-transparent text-xs font-semibold text-indigo-700 outline-none cursor-pointer"
                                >
                                    <option value="" className="text-slate-900 bg-white">
                                        {activeTab === 'assigned' ? 'All Assigned Leads' : 'All Sales Reps'}
                                    </option>
                                    <option value="unassigned" className="text-slate-900 bg-white">Unassigned Leads</option>
                                    {salesUsers.map(user => (
                                        <option key={user.id} value={user.id} className="text-slate-900 bg-white">
                                            {user.name || (user.first_name ? `${user.first_name} ${user.last_name || ''}`.trim() : user.username || `User #${user.id}`)}
                                        </option>
                                    ))}
                                </select>
                            </div>

                            {/* Status Filter */}
                            <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20">
                                <span className="text-xs font-semibold text-slate-500 whitespace-nowrap">Status:</span>
                                <select 
                                    value={selectedStageFilter}
                                    onChange={(e) => { setSelectedStageFilter(e.target.value); setCurrentPage(1); }}
                                    className="bg-transparent text-xs font-semibold text-indigo-700 outline-none cursor-pointer"
                                >
                                    <option value="" className="text-slate-900 bg-white">All Statuses</option>
                                    <option value="DUPLICATE" className="text-red-700 bg-rose-50 font-bold">DUPLICATE LEADS</option>
                                    {Object.keys(pipelineStages).map(stageId => (
                                        <option key={stageId} value={stageId} className="text-slate-900 bg-white">
                                            {pipelineStages[stageId]}
                                        </option>
                                    ))}
                                </select>
                            </div>

                            {/* Section Filter */}
                            <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20">
                                <span className="text-xs font-semibold text-slate-500 whitespace-nowrap">Section:</span>
                                <select
                                    value={selectedSectionFilter}
                                    onChange={(e) => {
                                        const newSection = e.target.value;
                                        setSelectedSectionFilter(newSection);
                                        if (newSection && selectedCampaignFilter) {
                                            const selectedCamp = campaigns.find(c => String(c.id) === String(selectedCampaignFilter));
                                            if (!selectedCamp || (selectedCamp.section || '').toUpperCase() !== newSection.toUpperCase()) {
                                                setSelectedCampaignFilter('');
                                            }
                                        }
                                        setCurrentPage(1);
                                    }}
                                    className="bg-transparent text-xs font-semibold text-indigo-700 outline-none cursor-pointer"
                                >
                                    <option value="" className="text-slate-900 bg-white">All Sections</option>
                                    <option value="REGULAR" className="text-slate-900 bg-white">Regular</option>
                                    <option value="CAREER_ACADEMY" className="text-slate-900 bg-white">Career Academy</option>
                                </select>
                            </div>

                            {/* Campaign Filter */}
                            <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20">
                                <span className="text-xs font-semibold text-slate-500 whitespace-nowrap">Campaign:</span>
                                <select
                                    value={selectedCampaignFilter}
                                    onChange={(e) => { setSelectedCampaignFilter(e.target.value); setCurrentPage(1); }}
                                    className="bg-transparent text-xs font-semibold text-indigo-700 outline-none cursor-pointer max-w-[140px]"
                                >
                                    <option value="" className="text-slate-900 bg-white">All Campaigns</option>
                                    {sectionFilteredCampaigns.map(c => (
                                        <option key={c.id} value={c.id} className="text-slate-900 bg-white">{c.name}</option>
                                    ))}
                                </select>
                            </div>

                            {/* Quick Date Presets */}
                            <div className="flex items-center gap-1 bg-slate-100 p-0.5 rounded-xl border border-slate-200/80">
                                <button 
                                    onClick={() => {
                                        const today = new Date().toISOString().split('T')[0];
                                        setLeadsStartDate(today);
                                        setLeadsEndDate(today);
                                        setCurrentPage(1);
                                    }}
                                    className="px-2 py-1 text-[11px] font-semibold text-slate-700 hover:text-indigo-600 hover:bg-white rounded-lg transition-all"
                                >
                                    Today
                                </button>
                                <button 
                                    onClick={() => {
                                        const y = new Date();
                                        y.setDate(y.getDate() - 1);
                                        const str = y.toISOString().split('T')[0];
                                        setLeadsStartDate(str);
                                        setLeadsEndDate(str);
                                        setCurrentPage(1);
                                    }}
                                    className="px-2 py-1 text-[11px] font-semibold text-slate-700 hover:text-indigo-600 hover:bg-white rounded-lg transition-all"
                                >
                                    Yesterday
                                </button>
                                <button 
                                    onClick={() => {
                                        const today = new Date();
                                        const firstDay = new Date(today);
                                        const day = today.getDay() || 7;
                                        if (day !== 1) firstDay.setDate(today.getDate() - (day - 1));
                                        setLeadsStartDate(firstDay.toISOString().split('T')[0]);
                                        setLeadsEndDate(today.toISOString().split('T')[0]);
                                        setCurrentPage(1);
                                    }}
                                    className="px-2 py-1 text-[11px] font-semibold text-slate-700 hover:text-indigo-600 hover:bg-white rounded-lg transition-all"
                                >
                                    This Week
                                </button>
                                <button 
                                    onClick={() => {
                                        const today = new Date();
                                        const firstDay = new Date(today.getFullYear(), today.getMonth(), 1);
                                        setLeadsStartDate(firstDay.toISOString().split('T')[0]);
                                        setLeadsEndDate(today.toISOString().split('T')[0]);
                                        setCurrentPage(1);
                                    }}
                                    className="px-2 py-1 text-[11px] font-semibold text-slate-700 hover:text-indigo-600 hover:bg-white rounded-lg transition-all"
                                >
                                    This Month
                                </button>
                            </div>

                            {/* Creation Date Filter */}
                            <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20">
                                <span className="text-xs font-semibold text-slate-500 whitespace-nowrap">Date:</span>
                                <input 
                                    type="date" 
                                    value={leadsStartDate} 
                                    onChange={(e) => { setLeadsStartDate(e.target.value); setCurrentPage(1); }} 
                                    className="px-1 text-xs outline-none bg-transparent text-slate-700 font-medium" 
                                />
                                <span className="text-slate-400 text-xs">to</span>
                                <input 
                                    type="date" 
                                    value={leadsEndDate} 
                                    onChange={(e) => { setLeadsEndDate(e.target.value); setCurrentPage(1); }} 
                                    className="px-1 text-xs outline-none bg-transparent text-slate-700 font-medium" 
                                />
                            </div>

                            {(leadsStartDate || leadsEndDate || selectedAssigneeFilter || selectedStageFilter || selectedSectionFilter || selectedCampaignFilter || searchTerm) && (
                                <button 
                                    onClick={() => { setLeadsStartDate(''); setLeadsEndDate(''); setSelectedAssigneeFilter(''); setSelectedStageFilter(''); setSelectedSectionFilter(''); setSelectedCampaignFilter(''); setSearchTerm(''); setCurrentPage(1); }}
                                    className="px-2.5 py-1 text-xs font-semibold text-rose-600 bg-rose-50 hover:bg-rose-100 rounded-xl transition-colors flex items-center gap-1 border border-rose-200/60"
                                    title="Reset all filters"
                                >
                                    ✕ Clear Filters
                                </button>
                            )}
                        </div>
                    </div>
                    
                    {/* Row 2: Actions & Bulk Assignment Toolbar */}
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-2.5 border-t border-slate-100">
                        <div className="text-xs font-medium text-slate-500">
                            Showing <strong className="text-slate-800">{sortedLeads.length}</strong> of <strong className="text-slate-800">{totalLeadsCount}</strong> leads
                        </div>

                        <div className="flex items-center gap-2 flex-wrap">
                            {activeTab === 'leads' && canAddManualLead && (
                                <button
                                    type="button"
                                    onClick={openManualLeadModal}
                                    className="flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold rounded-xl transition-colors shadow-xs"
                                >
                                    <UserPlus className="w-3.5 h-3.5" /> Add Lead Manually
                                </button>
                            )}
                            <button onClick={handleExportCSV} className="flex items-center gap-1.5 px-3 py-1.5 bg-slate-50 hover:bg-slate-100 border border-slate-200 text-slate-700 text-xs font-semibold rounded-xl transition-colors shadow-xs">
                                <Download className="w-3.5 h-3.5 text-slate-500" /> Export CSV
                            </button>
                            <span className="text-xs text-indigo-700 font-semibold px-2 border-l border-slate-200 pl-3 whitespace-nowrap">
                                {selectedLeads.length} selected
                            </span>
                            <select 
                                className="text-xs bg-white border border-indigo-200 rounded-xl px-3 py-1.5 text-slate-700 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 font-medium"
                                value={assignSalesUserId}
                                onChange={(e) => setAssignSalesUserId(e.target.value)}
                            >
                                <option value="" className="text-slate-900 bg-white">Assign to Sales Rep...</option>
                                {salesUsers.map(user => (
                                    <option key={user.id} value={user.id} className="text-slate-900 bg-white">
                                        {user.name || (user.first_name ? `${user.first_name} ${user.last_name || ''}`.trim() : user.username || `User #${user.id}`)}
                                    </option>
                                ))}
                            </select>
                            <button 
                                onClick={handleBulkAssign}
                                disabled={isAssigning || selectedLeads.length === 0 || !assignSalesUserId}
                                className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold rounded-xl transition-colors disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap shadow-xs"
                            >
                                {isAssigning ? 'Assigning...' : 'Assign'}
                            </button>
                            {canAssignTasks && selectedLeads.length > 0 && (
                                <button
                                    type="button"
                                    onClick={() => {
                                        setShowAssignTaskModal(true);
                                        setTaskName('');
                                        setTaskAssignee('');
                                        setTaskError('');
                                        setTransferOwnership(false);
                                    }}
                                    className="flex items-center gap-1.5 px-3.5 py-1.5 bg-white hover:bg-indigo-50 text-indigo-700 border border-indigo-200 text-xs font-semibold rounded-xl transition-colors whitespace-nowrap shadow-xs cursor-pointer"
                                    title="Assign selected leads as a task to a BDE executive"
                                >
                                    <CheckSquare className="w-3.5 h-3.5 text-indigo-600" />
                                    Assign as Task
                                </button>
                            )}
                        </div>
                    </div>
                </div>

                {/* Leads Table */}
                <div className="bg-white rounded-2xl shadow-sm border border-slate-100 overflow-hidden">
                    {leadsLoading ? (
                        <div className="text-center py-10">Loading leads...</div>
                    ) : (
                        <div className="overflow-x-auto">
                            <table className="w-full text-left border-collapse">
                                <thead>
                                    <tr className="bg-slate-50 text-slate-500 text-xs uppercase tracking-wider">
                                        <th className="px-6 py-4 w-12">
                                            <input 
                                                type="checkbox" 
                                                className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                                                onChange={selectAllLeads}
                                                checked={selectedLeads.length === leads.length && leads.length > 0}
                                            />
                                        </th>
                                        <th className="px-6 py-4 font-semibold">Lead Name & ID</th>
                                        <th className="px-6 py-4 font-semibold">Contact Info</th>
                                        <th className="px-6 py-4 font-semibold">Assigned To</th>
                                        {selectedStageFilter === 'DUPLICATE' && (
                                            <th className="px-6 py-4 font-semibold">Original Assigned To</th>
                                        )}
                                        <th className="px-6 py-4 font-semibold">Created By</th>
                                        <th className="px-6 py-4 font-semibold">Status</th>
                                        <th className="px-6 py-4 font-semibold">Available time</th>
                                        <th className="px-6 py-4 font-semibold cursor-pointer group" onClick={() => setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc')}>
                                            <div className="flex items-center gap-1.5">
                                                Date Created
                                                <ArrowUpDown className="w-3.5 h-3.5 text-slate-400 group-hover:text-indigo-600 transition-colors" />
                                            </div>
                                        </th>
                                        <th className="px-6 py-4 font-semibold text-right">Actions</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                    {sortedLeads.map((lead) => {
                                        const isDuplicate = (lead.lead_status || '').toUpperCase() === 'DUPLICATE';
                                        return (
                                            <tr key={lead.id} className={`transition-colors ${isDuplicate ? 'bg-red-50 text-red-900 font-medium border-l-4 border-red-500 hover:bg-red-100/75' : 'hover:bg-slate-50/50'}`}>
                                                <td className="px-6 py-4">
                                                    <input 
                                                        type="checkbox" 
                                                        disabled={isDuplicate}
                                                        title={isDuplicate ? "Duplicate leads cannot be assigned" : "Select lead for assignment"}
                                                        className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 disabled:opacity-30 disabled:cursor-not-allowed"
                                                        checked={selectedLeads.includes(lead.id)}
                                                        onChange={() => toggleLeadSelection(lead.id)}
                                                    />
                                                </td>
                                                <td className="px-6 py-4">
                                                     <div 
                                                         onClick={() => onLeadClick && onLeadClick(lead)}
                                                         className={`font-semibold cursor-pointer hover:text-indigo-600 transition-colors ${isDuplicate ? 'text-red-950 font-bold' : 'text-slate-800'}`}
                                                     >
                                                         {lead.first_name} {lead.last_name}
                                                     </div>
                                                     <div className="flex items-center gap-2 mt-0.5">
                                                         <span className={`text-[10px] font-mono ${isDuplicate ? 'text-red-700/80' : 'text-slate-400'}`}>{lead.crm_student_id}</span>
                                                         {lead.campaign_name && (
                                                             <span className={`text-[9px] font-bold px-1.5 py-0.25 rounded-md ${
                                                                 isDuplicate 
                                                                     ? 'bg-red-200/60 text-red-800 border border-red-300/40' 
                                                                     : 'bg-indigo-50 text-indigo-700 border border-indigo-100/50'
                                                             }`}>
                                                                {lead.campaign_name}
                                                             </span>
                                                         )}
                                                     </div>
                                                 </td>
                                                <td className="px-6 py-4">
                                                    <div className={`text-sm ${isDuplicate ? 'text-red-900 font-semibold' : 'text-slate-700'}`}>{lead.mobile || '—'}</div>
                                                    <div className={`text-xs mt-0.5 ${isDuplicate ? 'text-red-700/80' : 'text-slate-500'}`}>{lead.email || ''}</div>
                                                </td>
                                                <td className="px-6 py-4">
                                                    {lead.assigned_to_name ? (
                                                        <span className="inline-flex items-center px-2 py-1 rounded-md text-xs font-medium bg-blue-50 text-blue-700 border border-blue-100">
                                                            {lead.assigned_to_name}
                                                        </span>
                                                    ) : (
                                                        <span className={`text-xs italic ${isDuplicate ? 'text-red-600/70 font-semibold' : 'text-slate-400'}`}>Unassigned</span>
                                                    )}
                                                </td>
                                                {selectedStageFilter === 'DUPLICATE' && (
                                                    <td className="px-6 py-4">
                                                        {lead.original_assigned_bde ? (
                                                            <span className="inline-flex items-center px-2 py-1 rounded-md text-xs font-medium bg-blue-50 text-blue-700 border border-blue-100">
                                                                {lead.original_assigned_bde}
                                                            </span>
                                                        ) : (
                                                            <span className={`text-xs italic ${isDuplicate ? 'text-red-600/70 font-semibold' : 'text-slate-400'}`}>Not Available</span>
                                                        )}
                                                    </td>
                                                )}
                                                <td className={`px-6 py-4 text-sm ${isDuplicate ? 'text-red-800' : 'text-slate-600'}`}>
                                                    {lead.created_by_name || '-'}
                                                </td>
                                                <td className="px-6 py-4">
                                                    {(() => {
                                                        const displayStatus = isDuplicate ? 'DUPLICATE' : (
                                                            lead.lead_status_display ||
                                                            (lead.lead_stage_id != null ? pipelineStages[lead.lead_stage_id] : null) ||
                                                            pipelineStages[lead.lead_status] ||
                                                            lead.lead_status ||
                                                            'Pending'
                                                        );
                                                        const isResolved = lead.is_lead_status_resolved !== false;
                                                        const statusLower = displayStatus.toLowerCase();
                                                        const isNew = /new|pending/i.test(statusLower) || lead.lead_status === 'Pending' || lead.lead_status === 'NEW';
                                                        const isEnrolled = /enroll|convert/i.test(statusLower) || lead.lead_status === 'Enrolled';

                                                        const badgeClass = isDuplicate
                                                            ? 'bg-red-200 text-red-900 border border-red-300'
                                                            : !isResolved
                                                            ? 'bg-amber-100 text-amber-800 border border-amber-300'
                                                            : isNew
                                                            ? 'bg-emerald-100 text-emerald-700'
                                                            : isEnrolled
                                                            ? 'bg-green-50 text-green-600'
                                                            : 'bg-slate-100 text-slate-600';

                                                        return (
                                                            <span className={`px-2.5 py-1 text-[10px] font-bold rounded-md whitespace-nowrap uppercase tracking-wide ${badgeClass}`}>
                                                                {displayStatus}
                                                            </span>
                                                        );
                                                    })()}
                                                </td>
                                                <td className={`px-6 py-4 text-sm ${isDuplicate ? 'text-red-800' : 'text-slate-500'}`}>
                                                    {lead.preferred_contact_time || '—'}
                                                </td>
                                                <td className={`px-6 py-4 text-sm ${isDuplicate ? 'text-red-800' : 'text-slate-500'}`}>
                                                    {lead.created_at ? new Date(lead.created_at).toLocaleDateString() : '—'}
                                                </td>
                                                <td className="px-6 py-4 text-right flex justify-end gap-1.5">
                                                     <button 
                                                         onClick={() => handleEditLeadClick(lead)}
                                                         className={`p-1.5 rounded-lg transition-colors border border-transparent ${isDuplicate ? 'text-red-500 hover:text-red-850 hover:bg-red-200/50' : 'text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 hover:border-indigo-100'}`}
                                                         title="Edit Lead"
                                                     >
                                                         <Edit2 className="w-4 h-4" />
                                                     </button>
                                                     {authUser?.role === 'SUPER_ADMIN' && (
                                                         <button 
                                                             onClick={() => handleDeleteLead(lead.id)}
                                                             className={`p-1.5 rounded-lg transition-colors border border-transparent ${isDuplicate ? 'text-red-500 hover:text-red-850 hover:bg-red-200/50' : 'text-slate-400 hover:text-red-600 hover:bg-red-50 hover:border-red-100'}`}
                                                             title="Delete Lead"
                                                         >
                                                             <Trash2 className="w-4 h-4" />
                                                         </button>
                                                     )}
                                                 </td>
                                            </tr>
                                        );
                                    })}
                                    {sortedLeads.length === 0 && (
                                        <tr><td colSpan={selectedStageFilter === 'DUPLICATE' ? 10 : 9} className="px-6 py-8 text-center text-slate-500">No leads found</td></tr>
                                    )}
                                </tbody>
                            </table>
                        </div>
                    )}
                    
                    {/* Pagination Controls */}
                    {totalPages > 1 && (
                        <div className="flex items-center justify-between px-6 py-4 border-t border-slate-100 bg-slate-50/50">
                            <span className="text-sm text-slate-500">
                                Page <span className="font-medium text-slate-700">{currentPage}</span> of <span className="font-medium text-slate-700">{totalPages}</span>
                            </span>
                            <div className="flex items-center gap-2">
                                <button
                                    onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
                                    disabled={currentPage === 1}
                                    className="p-1.5 rounded-lg border border-slate-200 text-slate-600 hover:bg-white hover:text-indigo-600 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                                >
                                    <ChevronLeft className="w-4 h-4" />
                                </button>
                                <button
                                    onClick={() => setCurrentPage(p => Math.min(totalPages, p + 1))}
                                    disabled={currentPage === totalPages}
                                    className="p-1.5 rounded-lg border border-slate-200 text-slate-600 hover:bg-white hover:text-indigo-600 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                                >
                                    <ChevronRight className="w-4 h-4" />
                                </button>
                            </div>
                        </div>
                    )}
                </div>
            </div>
        );
    };

    return (
        <div className="max-w-7xl mx-auto space-y-6 p-10">
            {/* Header & Tabs */}
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-200 pb-4">
                <div className="flex bg-slate-100 p-1 rounded-xl w-full md:w-auto overflow-x-auto">
                    {['SUPER_ADMIN', 'ADMIN', 'MARKETER'].includes(authUser?.role) && (
                        <>
                            <button 
                                onClick={() => setActiveTab('dashboard')}
                                className={`px-5 py-2 text-sm font-medium rounded-lg transition-all whitespace-nowrap ${activeTab === 'dashboard' ? 'bg-white text-indigo-600 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                            >
                                Dashboard
                            </button>
                            <button 
                                onClick={() => setActiveTab('campaigns')}
                                className={`px-5 py-2 text-sm font-medium rounded-lg transition-all whitespace-nowrap ${activeTab === 'campaigns' ? 'bg-white text-indigo-600 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                            >
                                Campaigns
                            </button>
                        </>
                    )}
                    <button 
                        onClick={() => setActiveTab('leads')}
                        className={`px-5 py-2 text-sm font-medium rounded-lg transition-all whitespace-nowrap ${activeTab === 'leads' ? 'bg-white text-indigo-600 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                    >
                        Leads Table
                    </button>
                    <button 
                        onClick={() => setActiveTab('assigned')}
                        className={`px-5 py-2 text-sm font-medium rounded-lg transition-all whitespace-nowrap ${activeTab === 'assigned' ? 'bg-white text-indigo-600 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                    >
                        Assigned Leads
                    </button>
                </div>
            </div>

            {/* Tab Contents */}
            <div className="mt-6">
                {activeTab === 'dashboard' && renderDashboard()}
                {activeTab === 'campaigns' && renderCampaigns()}
                {(activeTab === 'leads' || activeTab === 'assigned') && renderLeadsTable()}
            </div>

            {/* Add Lead Manually Modal */}
            {isManualLeadOpen && (() => {
                const inputCls = 'w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none text-sm disabled:opacity-60';
                const labelCls = 'block text-xs font-semibold text-slate-600 mb-1';
                const sectionLocked = Boolean(manualOptions?.locked_section);
                const campaignsList = manualOptions?.campaigns || [];
                const bdeList = manualOptions?.bdes || [];
                const showAuto = Boolean(manualOptions?.can_auto_assign && selectedManualCampaign?.auto_assign_available);
                const setField = (key) => (e) => {
                    const value = e.target.value;
                    setManualLead(prev => ({ ...prev, [key]: value }));
                    // A changed number / email makes the last warning or duplicate result out of date
                    if (key === 'phone' || key === 'country_code') setManualCcWarning(null);
                    if (key === 'phone' || key === 'country_code' || key === 'email') setManualDuplicate(null);
                };
                const matchedLabel = {
                    phone: 'this phone number',
                    email: 'this email',
                    phone_and_email: 'this phone number and email',
                }[manualDuplicate?.matched_field] || 'these details';
                return (
                    <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center z-50 p-4">
                        <motion.div initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} className="bg-white rounded-2xl shadow-xl w-full max-w-lg overflow-hidden flex flex-col max-h-[90vh]">
                            <div className="px-6 py-4 border-b border-slate-100 flex justify-between items-center bg-slate-50/50">
                                <h2 className="text-lg font-bold text-slate-800">Add Lead Manually</h2>
                                <button type="button" onClick={closeManualLeadModal} className="text-slate-400 hover:text-slate-600 p-1 rounded-lg hover:bg-slate-100">
                                    <X className="w-5 h-5" />
                                </button>
                            </div>

                            {manualResult ? (
                                <div className="p-6 space-y-4">
                                    <div className="flex items-center gap-2 text-emerald-700 font-semibold">
                                        <CheckCircle className="w-5 h-5" /> Lead added
                                    </div>
                                    <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 text-sm space-y-1.5">
                                        <div><span className="text-slate-500">CRM ID:</span> <strong className="font-mono">{manualResult.crm_id}</strong></div>
                                        <div><span className="text-slate-500">Assigned BDE:</span> <strong>{manualResult.assigned_to_name || 'Unassigned'}</strong></div>
                                        <div><span className="text-slate-500">Campaign:</span> {manualResult.campaign_name}</div>
                                    </div>
                                    <div className="flex justify-end gap-2">
                                        <button type="button" onClick={openManualLeadModal} className="px-4 py-2 text-sm font-medium text-indigo-700 bg-indigo-50 border border-indigo-100 rounded-xl hover:bg-indigo-100">Add another</button>
                                        <button type="button" onClick={closeManualLeadModal} className="px-4 py-2 text-sm font-medium text-white bg-indigo-600 rounded-xl hover:bg-indigo-700">Done</button>
                                    </div>
                                </div>
                            ) : (
                                <form onSubmit={handleManualLeadSave} className="p-6 space-y-3 overflow-y-auto">
                                    <div>
                                        <label className={labelCls}>Section *</label>
                                        <select value={manualLead.section} onChange={(e) => applyManualSection(e.target.value)} disabled={sectionLocked || !manualOptions} className={inputCls} required>
                                            {!sectionLocked && <option value="">Choose a section...</option>}
                                            {(manualOptions?.sections || []).map(s => (
                                                <option key={s.value} value={s.value}>{s.label}</option>
                                            ))}
                                        </select>
                                    </div>
                                    <div>
                                        <label className={labelCls}>Campaign *</label>
                                        <select value={manualLead.campaign_id} onChange={(e) => setManualLead(prev => ({ ...prev, campaign_id: e.target.value, assigned_to: prev.assigned_to === 'auto' ? '' : prev.assigned_to }))} disabled={!manualLead.section || manualOptionsLoading} className={inputCls} required>
                                            <option value="">{manualLead.section ? (campaignsList.length ? 'Choose a campaign...' : 'No active campaigns for this section') : 'Choose a section first'}</option>
                                            {campaignsList.map(c => (
                                                <option key={c.id} value={c.id}>{c.name} ({c.platform_display}){c.section === 'BOTH' ? ' · Both sections' : ''}</option>
                                            ))}
                                        </select>
                                    </div>
                                    <div className="grid grid-cols-2 gap-3">
                                        <div>
                                            <label className={labelCls}>First name *</label>
                                            <input type="text" maxLength={50} value={manualLead.first_name} onChange={setField('first_name')} className={inputCls} required />
                                        </div>
                                        <div>
                                            <label className={labelCls}>Last name</label>
                                            <input type="text" maxLength={50} value={manualLead.last_name} onChange={setField('last_name')} className={inputCls} />
                                        </div>
                                    </div>
                                    <div className="grid grid-cols-3 gap-3">
                                        <div>
                                            <label className={labelCls}>Country code *</label>
                                            <input type="text" maxLength={5} value={manualLead.country_code} onChange={setField('country_code')} placeholder="+91" className={inputCls} required />
                                        </div>
                                        <div className="col-span-2">
                                            <label className={labelCls}>Phone *</label>
                                            <input id="manual-lead-phone" type="tel" maxLength={20} value={manualLead.phone} onChange={setField('phone')} placeholder="Number without country code" className={inputCls} required />
                                        </div>
                                    </div>
                                    <div>
                                        <label className={labelCls}>Email</label>
                                        <input type="email" value={manualLead.email} onChange={setField('email')} className={inputCls} />
                                    </div>
                                    <div className="grid grid-cols-2 gap-3">
                                        <div>
                                            <label className={labelCls}>City</label>
                                            <input type="text" maxLength={50} value={manualLead.city} onChange={setField('city')} className={inputCls} />
                                        </div>
                                        <div>
                                            <label className={labelCls}>Course</label>
                                            <input type="text" maxLength={500} value={manualLead.course} onChange={setField('course')} className={inputCls} />
                                        </div>
                                    </div>
                                    <div>
                                        <label className={labelCls}>Assign to BDE *</label>
                                        <select value={manualLead.assigned_to} onChange={setField('assigned_to')} disabled={!manualLead.section || manualOptionsLoading} className={inputCls} required>
                                            <option value="">{manualLead.section ? 'Choose a BDE...' : 'Choose a section first'}</option>
                                            {showAuto && <option value="auto">Auto-assign (campaign round-robin)</option>}
                                            {bdeList.map(u => (
                                                <option key={u.id} value={u.id}>{u.name}{u.sales_section === 'BOTH' ? ' (both sections)' : ''}</option>
                                            ))}
                                        </select>
                                    </div>
                                    <div>
                                        <label className={labelCls}>Note</label>
                                        <textarea rows={2} maxLength={2000} value={manualLead.note} onChange={setField('note')} className={inputCls} />
                                    </div>

                                    {manualCcWarning && (
                                        <div className="text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-xl px-3 py-2.5 space-y-2">
                                            <div className="flex items-start gap-2">
                                                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0 text-amber-600" />
                                                <span>
                                                    The phone number starts with the country code +{manualCcWarning.cc}. It will be saved as{' '}
                                                    <strong className="font-mono">{manualCcWarning.fullNumber}</strong>. Is this correct?
                                                </span>
                                            </div>
                                            <div className="flex justify-end gap-2">
                                                <button type="button" onClick={() => { setManualCcWarning(null); document.getElementById('manual-lead-phone')?.focus(); }} className="px-3 py-1.5 text-xs font-semibold text-amber-900 bg-white border border-amber-300 rounded-lg hover:bg-amber-100">Edit number</button>
                                                <button type="button" disabled={manualSaving} onClick={() => handleManualLeadSave(null, { skipCountryCodeCheck: true })} className="px-3 py-1.5 text-xs font-semibold text-white bg-amber-600 rounded-lg hover:bg-amber-700 disabled:opacity-50">Save anyway</button>
                                            </div>
                                        </div>
                                    )}

                                    {manualDuplicate && (
                                        <div className="text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-xl px-3 py-2.5 space-y-1.5">
                                            <div className="flex items-start gap-2 font-semibold">
                                                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0 text-amber-600" />
                                                <span>
                                                    {manualDuplicate.deleted
                                                        ? 'This lead was deleted. Contact a superadmin.'
                                                        : `A lead with ${matchedLabel} already exists.`}
                                                </span>
                                            </div>
                                            <div className="pl-6 text-xs space-y-0.5">
                                                <div>CRM ID: <strong className="font-mono">{manualDuplicate.crm_id}</strong></div>
                                                <div>Owner: <strong>{manualDuplicate.owner || 'Unassigned'}</strong></div>
                                                {manualDuplicate.can_view && manualDuplicate.status && (
                                                    <div>Status: <strong>{manualDuplicate.status}</strong></div>
                                                )}
                                                <div className="text-amber-700">Nothing was created. You can correct the details above.</div>
                                            </div>
                                            {manualDuplicate.can_view && manualDuplicate.lead_id && !manualDuplicate.deleted && (
                                                <div className="flex justify-end">
                                                    <button type="button" onClick={() => viewExistingLead(manualDuplicate.lead_id)} className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-indigo-700 bg-white border border-indigo-200 rounded-lg hover:bg-indigo-50">
                                                        <ExternalLink className="w-3.5 h-3.5" /> View existing lead
                                                    </button>
                                                </div>
                                            )}
                                        </div>
                                    )}

                                    {manualError && (
                                        <div className="flex items-start gap-2 text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-xl px-3 py-2">
                                            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" /> <span>{manualError}</span>
                                        </div>
                                    )}

                                    <div className="flex justify-end gap-2 pt-2">
                                        <button type="button" onClick={closeManualLeadModal} className="px-4 py-2 text-sm font-medium text-slate-700 bg-white border border-slate-200 rounded-xl hover:bg-slate-50">Cancel</button>
                                        <button type="submit" disabled={manualSaving || manualOptionsLoading} className="px-4 py-2 text-sm font-medium text-white bg-indigo-600 rounded-xl hover:bg-indigo-700 disabled:opacity-50">
                                            {manualSaving ? 'Saving...' : 'Save Lead'}
                                        </button>
                                    </div>
                                </form>
                            )}
                        </motion.div>
                    </div>
                );
            })()}

            {/* Bulk Upload Modal */}
            {isUploadModalOpen && (
                <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center z-50 p-4">
                    <motion.div initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} className="bg-white rounded-2xl shadow-xl w-full max-w-lg overflow-hidden flex flex-col max-h-[85vh]">
                        <div className="px-6 py-4 border-b border-slate-100 flex justify-between items-center bg-slate-50/50">
                            <h2 className="text-lg font-bold text-slate-800">Bulk Upload Leads CSV</h2>
                            <button onClick={() => { setIsUploadModalOpen(false); setUploadStats(null); setUploadFile(null); }} className="text-slate-400 hover:text-slate-600 p-1 rounded-lg hover:bg-slate-100">
                                <X className="w-5 h-5" />
                            </button>
                        </div>
                        
                        {uploadStats ? (
                            <div className="p-6 flex-1 overflow-y-auto space-y-6">
                                {/* Live Progress Bar */}
                                <div>
                                    <div className="flex justify-between text-sm font-semibold text-slate-700 mb-2">
                                        <span>{isUploading ? 'Uploading leads...' : 'Upload Completed!'}</span>
                                        <span>{uploadStats.processed} / {uploadStats.total} ({Math.round((uploadStats.processed / (uploadStats.total || 1)) * 100)}%)</span>
                                    </div>
                                    <div className="w-full bg-slate-100 rounded-full h-3.5 overflow-hidden">
                                        <div 
                                            className="bg-indigo-600 h-full rounded-full transition-all duration-300"
                                            style={{ width: `${(uploadStats.processed / (uploadStats.total || 1)) * 100}%` }}
                                        />
                                    </div>
                                </div>

                                {/* Stats Grid */}
                                <div className="grid grid-cols-3 gap-4 text-center">
                                    <div className="bg-green-50 border border-green-100 p-3 rounded-xl">
                                        <span className="block text-xs font-medium text-green-700">Added</span>
                                        <span className="text-lg font-bold text-green-800">{uploadStats.success}</span>
                                    </div>
                                    <div className="bg-amber-50 border border-amber-100 p-3 rounded-xl">
                                        <span className="block text-xs font-medium text-amber-700">Duplicates</span>
                                        <span className="text-lg font-bold text-amber-800">{uploadStats.duplicates}</span>
                                    </div>
                                    <div className="bg-rose-50 border border-rose-100 p-3 rounded-xl">
                                        <span className="block text-xs font-medium text-rose-700">Failed</span>
                                        <span className="text-lg font-bold text-rose-800">{uploadStats.failed}</span>
                                    </div>
                                </div>

                                {/* Failed Rows Log */}
                                {uploadStats.errors.length > 0 && (
                                    <div className="space-y-2">
                                        <span className="text-sm font-bold text-slate-700 block">Failed Rows / Error Log</span>
                                        <div className="border border-slate-100 rounded-xl overflow-hidden max-h-48 overflow-y-auto">
                                            <table className="w-full text-left text-xs border-collapse">
                                                <thead>
                                                    <tr className="bg-slate-50 border-b border-slate-100 text-slate-600 font-semibold">
                                                        <th className="px-3 py-2">Row</th>
                                                        <th className="px-3 py-2">Name</th>
                                                        <th className="px-3 py-2">Reason</th>
                                                    </tr>
                                                </thead>
                                                <tbody>
                                                    {uploadStats.errors.map((err, index) => (
                                                        <tr key={index} className="border-b border-slate-100 hover:bg-slate-50/50 text-slate-700">
                                                            <td className="px-3 py-2 font-medium text-rose-600">Row {err.rowNumber}</td>
                                                            <td className="px-3 py-2 truncate max-w-[100px]">{err.name}</td>
                                                            <td className="px-3 py-2 text-[11px] text-slate-500 font-mono break-all">{err.error}</td>
                                                        </tr>
                                                    ))}
                                                </tbody>
                                            </table>
                                        </div>
                                    </div>
                                )}

                                {!isUploading && (
                                    <div className="flex justify-end pt-4 border-t border-slate-100">
                                        <button 
                                            type="button" 
                                            onClick={() => { setIsUploadModalOpen(false); setUploadStats(null); setUploadFile(null); }}
                                            className="px-6 py-2.5 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-xl shadow-sm"
                                        >
                                            Done
                                        </button>
                                    </div>
                                )}
                            </div>
                        ) : (
                            <form onSubmit={handleBulkUpload} className="p-6 space-y-5">
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1.5">Select Campaign *</label>
                                    <select required value={uploadCampaignId} onChange={(e) => setUploadCampaignId(e.target.value)} className="w-full px-4 py-2.5 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all">
                                        <option value="">-- Choose a Campaign --</option>
                                        {campaigns.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                                    </select>
                                </div>
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1.5">Select Program</label>
                                    <select value={uploadProgramId} onChange={(e) => setUploadProgramId(e.target.value)} className="w-full px-4 py-2.5 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all">
                                        <option value="">-- Default Program --</option>
                                        {programs.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                                    </select>
                                </div>
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1.5">Upload CSV / Excel File *</label>
                                    <input required type="file" accept=".csv, .xlsx, .xls" onChange={(e) => setUploadFile(e.target.files[0])} className="w-full text-sm text-slate-500 file:mr-4 file:py-2.5 file:px-4 file:rounded-xl file:border-0 file:text-sm file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100" />
                                    <div className="flex items-center justify-between mt-2">
                                        <p className="text-[10px] text-slate-500 leading-relaxed">
                                            CSV/Excel must include columns: <b>Name</b>, <b>date</b>, <b>place</b>, <b>contact</b>, <b>email</b>, <b>tag</b>.
                                        </p>
                                        <a 
                                            href="data:text/csv;charset=utf-8,Name,date,place,contact,email,tag%0A" 
                                            download="leads_template.csv"
                                            className="text-[11px] text-indigo-600 hover:text-indigo-800 font-semibold whitespace-nowrap flex items-center gap-1 bg-indigo-50 hover:bg-indigo-100 px-2 py-1 rounded transition-colors"
                                        >
                                            <Download size={12} />
                                            Template
                                        </a>
                                    </div>
                                </div>
                                <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                                    <button type="button" onClick={() => { setIsUploadModalOpen(false); setUploadFile(null); }} className="px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50 rounded-xl">Cancel</button>
                                    <button type="submit" disabled={isUploading} className="px-6 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-xl disabled:opacity-50 flex items-center gap-2">
                                        Upload Leads
                                    </button>
                                </div>
                            </form>
                        )}
                    </motion.div>
                </div>
            )}

            {/* Create Campaign Modal */}
            {isCreateModalOpen && (
                <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center z-50 p-4">
                    <motion.div initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} className="bg-white rounded-2xl shadow-xl w-full max-w-2xl overflow-hidden max-h-[90vh] overflow-y-auto">
                        <div className="px-6 py-4 border-b border-slate-100 flex justify-between items-center bg-slate-50/50">
                            <h2 className="text-lg font-bold text-slate-800">{editingCampaign ? 'Edit Campaign' : 'Create New Campaign'}</h2>
                            <button onClick={() => { setIsCreateModalOpen(false); setEditingCampaign(null); }} className="text-slate-400 hover:text-slate-600 p-1 rounded-lg hover:bg-slate-100">
                                <X className="w-5 h-5" />
                            </button>
                        </div>
                        <form onSubmit={handleSaveCampaign} className="p-6 space-y-4">
                            <div>
                                <label className="block text-sm font-medium text-slate-700 mb-1">Campaign Name *</label>
                                <input required type="text" value={formData.name} onChange={(e) => setFormData({...formData, name: e.target.value})} className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all" />
                            </div>
                            <div className="grid grid-cols-2 gap-4">
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1">Platform</label>
                                    <select value={formData.platform} onChange={(e) => setFormData({...formData, platform: e.target.value})} className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none">
                                        <option value="FACEBOOK">Facebook Ads</option>
                                        <option value="GOOGLE">Google Ads</option>
                                        <option value="INSTAGRAM">Instagram Ads</option>
                                        <option value="LINKEDIN">LinkedIn Ads</option>
                                        <option value="WALKIN">Walk-in / Offline</option>
                                        <option value="OTHER">Other</option>
                                    </select>
                                </div>
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1">Status</label>
                                    <select value={formData.status} onChange={(e) => setFormData({...formData, status: e.target.value})} className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none">
                                        <option value="ACTIVE">Active</option>
                                        <option value="PAUSED">Paused</option>
                                        <option value="COMPLETED">Completed</option>
                                    </select>
                                </div>
                            </div>
                            <div className="grid grid-cols-2 gap-4">
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1">Section</label>
                                    <select
                                        value={formData.section}
                                        onChange={(e) => {
                                            const nextSection = e.target.value;
                                            setFormData({
                                                ...formData,
                                                section: nextSection,
                                                auto_assign_to: filterAutoAssignBySection(formData.auto_assign_to, nextSection)
                                            });
                                        }}
                                        className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none"
                                    >
                                        <option value="BOTH">Both</option>
                                        <option value="CAREER_ACADEMY">Career Academy</option>
                                        <option value="REGULAR">Regular</option>
                                    </select>
                                </div>
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-slate-700 mb-1">Budget (₹)</label>
                                <input type="number" step="0.01" value={formData.budget} onChange={(e) => setFormData({...formData, budget: e.target.value})} className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all" />
                            </div>
                            <div className="grid grid-cols-2 gap-4">
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1">Start Date</label>
                                    <input type="date" value={formData.start_date} onChange={(e) => setFormData({...formData, start_date: e.target.value})} className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none" />
                                </div>
                                <div>
                                    <label className="block text-sm font-medium text-slate-700 mb-1">End Date</label>
                                    <input type="date" value={formData.end_date} onChange={(e) => setFormData({...formData, end_date: e.target.value})} className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none" />
                                </div>
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-slate-700 mb-1">Description</label>
                                <textarea rows="3" value={formData.description} onChange={(e) => setFormData({...formData, description: e.target.value})} className="w-full px-4 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all"></textarea>
                            </div>

                            {/* Meta Facebook Lead Ads Integration Section */}
                            {(formData.platform === 'FACEBOOK' || formData.platform === 'INSTAGRAM') && (
                                <div className="border border-blue-100 rounded-xl p-4 bg-blue-50/40 space-y-3">
                                    <div className="flex items-center gap-2 mb-2">
                                        <div className="w-6 h-6 rounded-full bg-blue-600 flex items-center justify-center">
                                            <svg className="w-3.5 h-3.5 text-white" fill="currentColor" viewBox="0 0 24 24"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"/></svg>
                                        </div>
                                        <span className="text-sm font-semibold text-blue-800">Meta Lead Ads Auto-Import</span>
                                        <span className="text-xs text-blue-500 bg-blue-100 px-2 py-0.5 rounded-full">Optional</span>
                                    </div>
                                    <p className="text-xs text-blue-600">When enabled, leads from your Meta Lead Ad form automatically appear in the CRM Leads Table.</p>
                                    <div className="grid grid-cols-2 gap-3">
                                        <div>
                                            <label className="block text-xs font-medium text-slate-600 mb-1">Meta Page ID</label>
                                            <input type="text" placeholder="e.g. 123456789" value={formData.meta_page_id || ''} onChange={(e) => setFormData({...formData, meta_page_id: e.target.value})} className="w-full px-3 py-2 bg-white border border-blue-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500/20 outline-none" />
                                        </div>
                                        <div>
                                            <label className="block text-xs font-medium text-slate-600 mb-1">Meta Form ID</label>
                                            <input type="text" placeholder="Lead Ad Form ID" value={formData.meta_form_id || ''} onChange={(e) => setFormData({...formData, meta_form_id: e.target.value})} className="w-full px-3 py-2 bg-white border border-blue-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500/20 outline-none" />
                                        </div>
                                        <div>
                                            <label className="block text-xs font-medium text-slate-600 mb-1">Meta Pixel ID</label>
                                            <input type="text" placeholder="For Conversions API" value={formData.meta_pixel_id || ''} onChange={(e) => setFormData({...formData, meta_pixel_id: e.target.value})} className="w-full px-3 py-2 bg-white border border-blue-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500/20 outline-none" />
                                        </div>
                                        <div>
                                            <label className="block text-xs font-medium text-slate-600 mb-1">Meta Ad ID <span className="text-slate-400">(optional)</span></label>
                                            <input type="text" placeholder="Specific Ad ID" value={formData.meta_ad_id || ''} onChange={(e) => setFormData({...formData, meta_ad_id: e.target.value})} className="w-full px-3 py-2 bg-white border border-blue-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500/20 outline-none" />
                                        </div>
                                    </div>
                                    <div>
                                        <label className="block text-xs font-medium text-slate-600 mb-1">Page Access Token 🔒</label>
                                        <input type="password" placeholder="Meta Page Access Token (keep secret)" value={formData.meta_access_token || ''} onChange={(e) => setFormData({...formData, meta_access_token: e.target.value})} className="w-full px-3 py-2 bg-white border border-blue-200 rounded-lg text-sm focus:ring-2 focus:ring-blue-500/20 outline-none" />
                                        <p className="text-xs text-slate-400 mt-1">Get this from Meta Business Settings → Pages → Your Page → Page Access Token</p>
                                    </div>
                                    <div className="flex items-center gap-3 pt-1">
                                        <label className="relative inline-flex items-center cursor-pointer">
                                            <input type="checkbox" checked={formData.meta_auto_import || false} onChange={(e) => setFormData({...formData, meta_auto_import: e.target.checked})} className="sr-only peer" />
                                            <div className="w-10 h-5 bg-slate-200 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-5 peer-checked:after:border-white after:content-[''] after:absolute after:top-0.5 after:left-0.5 after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-blue-600"></div>
                                        </label>
                                        <span className="text-sm text-slate-700 font-medium">Enable Auto-Import for this Campaign</span>
                                    </div>
                                </div>
                            )}

                            {/* Google Sheets API Direct Sync */}
                            {(formData.platform === 'OTHER' || formData.platform === 'GOOGLE' || Boolean(formData.google_spreadsheet_id)) && (
                                <div className="border border-emerald-100 rounded-xl p-4 bg-emerald-50/20 space-y-4">
                                    <div className="flex items-center gap-2">
                                        <div className="w-7 h-7 bg-emerald-600 rounded-lg flex items-center justify-center">
                                            <Link className="w-3.5 h-3.5 text-white" />
                                        </div>
                                        <span className="text-sm font-semibold text-emerald-800">Google Sheets Direct Sync</span>
                                        <span className="text-xs text-emerald-500 bg-emerald-100 px-2 py-0.5 rounded-full">New API</span>
                                    </div>
                                    <p className="text-xs text-emerald-600">Connect a Google Sheet directly using OAuth to automatically fetch student records.</p>
                                    
                                    {!editingCampaign?.id ? (
                                        <p className="text-xs text-slate-400 italic">Please save this campaign first to configure Google Sheets integration.</p>
                                    ) : (
                                        <div className="space-y-3">
                                            <div className="flex items-center gap-3">
                                                <button
                                                    type="button"
                                                    onClick={handleConnectGoogle}
                                                    className="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg text-xs font-semibold shadow-xs flex items-center gap-1.5 transition-colors"
                                                >
                                                    Authenticate with Google
                                                </button>
                                                <span className="text-[11px] text-slate-500">Redirects to Google OAuth verification</span>
                                            </div>

                                            {isLoadingSheets ? (
                                                <p className="text-xs text-slate-500 animate-pulse">Loading spreadsheets from Google Drive...</p>
                                            ) : (
                                                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                                                    <div>
                                                        <label className="block text-[11px] font-medium text-slate-600 mb-1">Select Spreadsheet</label>
                                                        <select
                                                            value={formData.google_spreadsheet_id || ''}
                                                            onChange={(e) => setFormData({ ...formData, google_spreadsheet_id: e.target.value })}
                                                            className="w-full px-3 py-1.5 bg-white border border-emerald-200 rounded-lg text-xs focus:ring-2 focus:ring-emerald-500/20 outline-none"
                                                        >
                                                            <option value="">-- Choose Spreadsheet --</option>
                                                            {googleSheets.map(sheet => (
                                                                <option key={sheet.id} value={sheet.id}>{sheet.name}</option>
                                                            ))}
                                                            {formData.google_spreadsheet_id && !googleSheets.some(s => s.id === formData.google_spreadsheet_id) && (
                                                                <option value={formData.google_spreadsheet_id}>Connected Spreadsheet</option>
                                                            )}
                                                        </select>
                                                    </div>
                                                    <div>
                                                        <label className="block text-[11px] font-medium text-slate-600 mb-1">Sheet Tab Name</label>
                                                        <input
                                                            type="text"
                                                            placeholder="e.g. Sheet1"
                                                            value={formData.google_sheet_name || 'Sheet1'}
                                                            onChange={(e) => setFormData({ ...formData, google_sheet_name: e.target.value })}
                                                            className="w-full px-3 py-1.5 bg-white border border-emerald-200 rounded-lg text-xs focus:ring-2 focus:ring-emerald-500/20 outline-none"
                                                        />
                                                    </div>
                                                </div>
                                            )}

                                            {formData.google_spreadsheet_id && (
                                                <div className="flex flex-col gap-3 pt-2">
                                                    <div className="flex items-center gap-3">
                                                        <label className="relative inline-flex items-center cursor-pointer">
                                                            <input 
                                                                type="checkbox" 
                                                                checked={formData.google_auto_sync || false} 
                                                                onChange={(e) => setFormData({...formData, google_auto_sync: e.target.checked})} 
                                                                className="sr-only peer" 
                                                            />
                                                            <div className="w-10 h-5 bg-slate-200 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-5 peer-checked:after:border-white after:content-[''] after:absolute after:top-0.5 after:left-0.5 after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-emerald-600"></div>
                                                        </label>
                                                        <span className="text-xs text-slate-700 font-semibold">Enable Background Auto-Sync</span>
                                                    </div>
                                                    
                                                    <div className="flex items-center gap-3">
                                                        <label className="relative inline-flex items-center cursor-pointer">
                                                            <input 
                                                                type="checkbox" 
                                                                checked={forceFullSync} 
                                                                onChange={(e) => setForceFullSync(e.target.checked)} 
                                                                className="sr-only peer" 
                                                            />
                                                            <div className="w-10 h-5 bg-slate-200 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-5 peer-checked:after:border-white after:content-[''] after:absolute after:top-0.5 after:left-0.5 after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-amber-600"></div>
                                                        </label>
                                                        <span className="text-xs text-slate-700 font-semibold">Force Full Sync (re-scan entire sheet)</span>
                                                    </div>
                                                    
                                                    <button
                                                        type="button"
                                                        disabled={isSyncingSheets}
                                                        onClick={handleSyncGoogleSheet}
                                                        className="w-fit px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 disabled:bg-indigo-300 text-white rounded-lg text-xs font-semibold shadow-xs flex items-center gap-2 transition-colors"
                                                    >
                                                        {isSyncingSheets ? 'Syncing...' : 'Sync Leads Now'}
                                                    </button>
                                                </div>
                                            )}
                                        </div>
                                    )}
                                </div>
                            )}

                            {/* Auto-Assignment Checklist (Permanently Visible) */}
                            <div className="border border-slate-100 rounded-xl p-4 bg-slate-50/50 space-y-3">
                                <label className="block text-sm font-semibold text-slate-700">Auto-Assign Incoming Leads To (Round-Robin):</label>
                                <p className="text-[11px] text-slate-500">Selected active reps will receive new leads from this campaign sequentially.</p>
                                <div className="grid grid-cols-2 gap-2 max-h-36 overflow-y-auto bg-white p-2.5 rounded-lg border border-slate-200">
                                     {salesUsers
                                         .filter(user => {
                                             // If Campaign section is CAREER_ACADEMY, only show reps in CAREER_ACADEMY or BOTH
                                             if (formData.section === 'CAREER_ACADEMY') {
                                                 return user.sales_section === 'CAREER_ACADEMY' || user.sales_section === 'BOTH';
                                             }
                                             // If Campaign section is REGULAR, only show reps in REGULAR or BOTH
                                             if (formData.section === 'REGULAR') {
                                                 return user.sales_section === 'REGULAR' || user.sales_section === 'BOTH';
                                             }
                                             // Otherwise show all
                                             return true;
                                         })
                                         .map(user => {
                                             const userId = user.id;
                                             const isChecked = formData.auto_assign_to?.includes(userId);
                                             const displayName = user.name || (user.first_name ? `${user.first_name} ${user.last_name || ''}`.trim() : user.username || `User #${userId}`);
                                             return (
                                                 <label key={userId} className="flex items-center gap-2 px-2 py-1.5 hover:bg-slate-50 rounded-md cursor-pointer text-xs font-medium text-slate-700">
                                                     <input 
                                                         type="checkbox"
                                                         checked={isChecked}
                                                         className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                                                         onChange={(e) => {
                                                             const list = formData.auto_assign_to || [];
                                                             if (e.target.checked) {
                                                                 setFormData({ ...formData, auto_assign_to: [...list, userId] });
                                                             } else {
                                                                 setFormData({ ...formData, auto_assign_to: list.filter(id => id !== userId) });
                                                             }
                                                         }}
                                                     />
                                                     {displayName}
                                                     <span className="text-[9px] bg-slate-100 text-slate-500 px-1 py-0.25 rounded-md ml-auto whitespace-nowrap">
                                                         {user.sales_section === 'BOTH' ? 'Both' : user.sales_section === 'CAREER_ACADEMY' ? 'Career' : 'Regular'}
                                                     </span>
                                                 </label>
                                             );
                                         })}
                                    {salesUsers.length === 0 && (
                                        <span className="text-slate-400 italic text-xs col-span-2">No active sales representatives found.</span>
                                    )}
                                </div>
                            </div>

                            <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                                <button type="button" onClick={() => { setIsCreateModalOpen(false); setEditingCampaign(null); }} className="px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50 rounded-xl">Cancel</button>
                                <button type="submit" className="px-6 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-xl">Save Campaign</button>
                            </div>
                        </form>
                    </motion.div>
                </div>
            )}


            {/* Webhooks API Modal (Existing structure, untouched functionality) */}
            {isWebhooksModalOpen && (
                <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center z-50 p-4">
                    <motion.div initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} className="bg-white rounded-2xl shadow-xl w-full max-w-3xl overflow-hidden max-h-[90vh] flex flex-col">
                        <div className="px-6 py-4 border-b border-slate-100 flex justify-between items-center bg-slate-50/50">
                            <h2 className="text-lg font-bold text-slate-800">API & Webhooks Integration</h2>
                            <button onClick={() => setIsWebhooksModalOpen(false)} className="text-slate-400 hover:text-slate-600 p-1 rounded-lg hover:bg-slate-100">
                                <X className="w-5 h-5" />
                            </button>
                        </div>
                        <div className="p-6 overflow-y-auto space-y-6">
                            <div className="bg-indigo-50 text-indigo-800 p-4 rounded-xl text-sm leading-relaxed border border-indigo-100">
                                <strong>How it works:</strong> You can automatically create leads in the CRM by sending a POST request to any of your active Webhook URLs. This is perfect for integrating with Facebook Lead Ads, Zapier, or your own website forms.
                            </div>
                            <div>
                                <h3 className="font-bold text-slate-800 mb-3 text-sm uppercase tracking-wider">Your Active Endpoints</h3>
                                {webhooks.length === 0 ? (
                                    <div className="text-center py-6 border border-dashed border-slate-200 rounded-xl text-slate-500 text-sm">
                                        No webhook endpoints configured. Please create one via the Django Admin panel.
                                    </div>
                                ) : (
                                    <div className="space-y-3">
                                        {webhooks.map(wh => (
                                            <div key={wh.id} className="p-4 border border-slate-200 rounded-xl bg-slate-50">
                                                <div className="flex justify-between items-start mb-2">
                                                    <span className="font-semibold text-slate-800">{wh.name}</span>
                                                    <span className={`text-[10px] font-bold px-2 py-0.5 rounded uppercase ${wh.is_active ? 'bg-green-100 text-green-700' : 'bg-slate-200 text-slate-600'}`}>{wh.is_active ? 'Active' : 'Inactive'}</span>
                                                </div>
                                                <div className="flex items-center gap-2">
                                                    <code className="text-xs bg-slate-200 text-slate-700 px-2 py-1 rounded block w-full overflow-x-auto whitespace-nowrap">
                                                        {window.location.origin}/api/crm/webhooks/{wh.secret_token}/lead/
                                                    </code>
                                                </div>
                                            </div>
                                        ))}
                                    </div>
                                )}
                            </div>
                            <div>
                                <h3 className="font-bold text-slate-800 mb-3 text-sm uppercase tracking-wider">Expected JSON Payload</h3>
                                <div className="bg-slate-900 text-slate-300 p-4 rounded-xl text-xs font-mono overflow-x-auto leading-relaxed">
                                    {`{
  "first_name": "John",
  "last_name": "Doe",
  "email": "john@example.com",
  "mobile": "9876543210",
  "course_name": "Full Stack Dev",
  "campaign_name": "Summer FB Ads" // Matches with existing Campaign name
}`}
                                </div>
                            </div>
                        </div>
                    </motion.div>
                </div>
            )}

            {/* Edit Lead Modal */}
            {editingLead && (
                <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4 z-50">
                    <motion.div 
                        initial={{ opacity: 0, scale: 0.95 }}
                        animate={{ opacity: 1, scale: 1 }}
                        className="bg-white rounded-2xl shadow-xl w-full max-w-md overflow-hidden"
                    >
                        <div className="flex justify-between items-center p-5 border-b border-slate-100">
                            <h3 className="font-bold text-slate-800 text-lg flex items-center gap-2">
                                <Users className="w-5 h-5 text-indigo-500" />
                                Edit Lead Info
                            </h3>
                            <button onClick={() => setEditingLead(null)} className="text-slate-400 hover:text-red-500 transition-colors bg-slate-50 hover:bg-red-50 p-1.5 rounded-lg">
                                <X size={20} />
                            </button>
                        </div>
                        <form onSubmit={handleSaveLead} className="p-5 space-y-4">
                            {isWorkingAccessLeadEdit && (
                                <p className="text-[11px] text-amber-800 bg-amber-50/60 border border-amber-200 rounded-xl p-3">
                                    You are working on this lead through a task. You can change its pipeline status; other details can only be changed by the lead owner or a manager.
                                </p>
                            )}
                            {!isWorkingAccessLeadEdit && (<>
                            <div className="grid grid-cols-2 gap-4">
                                <div>
                                    <label className="block text-xs font-semibold text-slate-600 mb-1.5">First Name</label>
                                    <input 
                                        type="text" 
                                        required 
                                        className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all"
                                        value={leadFormData.first_name}
                                        onChange={(e) => setLeadFormData({...leadFormData, first_name: e.target.value})}
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs font-semibold text-slate-600 mb-1.5">Last Name</label>
                                    <input 
                                        type="text" 
                                        className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all"
                                        value={leadFormData.last_name}
                                        onChange={(e) => setLeadFormData({...leadFormData, last_name: e.target.value})}
                                    />
                                </div>
                            </div>
                            <div>
                                <label className="block text-xs font-semibold text-slate-600 mb-1.5">Mobile Phone (e.g. 91944...)</label>
                                <input 
                                    type="text" 
                                    className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all"
                                    value={leadFormData.mobile}
                                    onChange={(e) => setLeadFormData({...leadFormData, mobile: e.target.value})}
                                    placeholder="Enter accurate phone number..."
                                />
                            </div>
                            <div>
                                <label className="block text-xs font-semibold text-slate-600 mb-1.5">Email Address</label>
                                <input 
                                    type="email" 
                                    className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all"
                                    value={leadFormData.email}
                                    onChange={(e) => setLeadFormData({...leadFormData, email: e.target.value})}
                                />
                            </div>
                            </>)}
                            <div>
                                <label className="block text-xs font-semibold text-slate-600 mb-1.5">Pipeline Status</label>
                                <select 
                                    className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500/20 outline-none transition-all"
                                    value={leadFormData.lead_status}
                                    onChange={(e) => setLeadFormData({...leadFormData, lead_status: e.target.value})}
                                >
                                    <option value="">-- Select Status --</option>
                                    {leadFormData.lead_status && !pipelineStages[leadFormData.lead_status] && (
                                        <option value={leadFormData.lead_status}>
                                            {editingLead?.lead_status_display || leadFormData.lead_status}
                                        </option>
                                    )}
                                    {Object.entries(pipelineStages).map(([id, name]) => (
                                        <option key={id} value={id}>{name}</option>
                                    ))}
                                </select>
                            </div>

                            {/* Meta Lead Quality Feedback Section */}
                            {editingLead?.meta_lead_id && !isWorkingAccessLeadEdit && (
                                <div className="border border-blue-100 rounded-xl p-3 bg-blue-50/40">
                                    <div className="flex items-center gap-1.5 mb-2">
                                        <div className="w-4 h-4 rounded-full bg-blue-600 flex items-center justify-center">
                                            <svg className="w-2.5 h-2.5 text-white" fill="currentColor" viewBox="0 0 24 24"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"/></svg>
                                        </div>
                                        <span className="text-xs font-semibold text-blue-800">Meta Lead Quality Feedback</span>
                                    </div>
                                    <p className="text-xs text-blue-600 mb-2">Your feedback is sent to Meta to improve ad targeting quality.</p>
                                    <div className="flex gap-2">
                                        <button
                                            type="button"
                                            onClick={async () => {
                                                await fetch(`/api/crm/leads/${editingLead.id}/quality/`, {
                                                    method: 'PATCH',
                                                    headers: { 'Content-Type': 'application/json', 'Authorization': `Token ${localStorage.getItem('token')}` },
                                                    body: JSON.stringify({ lead_quality: 'QUALITY' })
                                                });
                                                setEditingLead({...editingLead, lead_quality: 'QUALITY'});
                                            }}
                                            className={`flex-1 py-1.5 text-xs font-semibold rounded-lg border transition-all flex items-center justify-center gap-1 ${editingLead?.lead_quality === 'QUALITY' ? 'bg-green-600 text-white border-green-600' : 'bg-white text-green-700 border-green-300 hover:bg-green-50'}`}
                                        >
                                            ✅ Quality Lead
                                        </button>
                                        <button
                                            type="button"
                                            onClick={async () => {
                                                await fetch(`/api/crm/leads/${editingLead.id}/quality/`, {
                                                    method: 'PATCH',
                                                    headers: { 'Content-Type': 'application/json', 'Authorization': `Token ${localStorage.getItem('token')}` },
                                                    body: JSON.stringify({ lead_quality: 'FAKE' })
                                                });
                                                setEditingLead({...editingLead, lead_quality: 'FAKE'});
                                            }}
                                            className={`flex-1 py-1.5 text-xs font-semibold rounded-lg border transition-all flex items-center justify-center gap-1 ${editingLead?.lead_quality === 'FAKE' ? 'bg-red-600 text-white border-red-600' : 'bg-white text-red-700 border-red-300 hover:bg-red-50'}`}
                                        >
                                            ❌ Fake / Junk
                                        </button>
                                    </div>
                                </div>
                            )}

                            <div className="pt-4 border-t border-slate-100 flex justify-end gap-3">
                                <button type="button" onClick={() => setEditingLead(null)} className="px-4 py-2 text-slate-600 bg-slate-100 hover:bg-slate-200 font-medium rounded-xl text-sm transition-colors">
                                    Cancel
                                </button>
                                <button type="submit" disabled={isSavingLead} className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white font-medium rounded-xl text-sm transition-colors shadow-sm disabled:opacity-50">
                                    {isSavingLead ? 'Saving...' : 'Save Lead'}
                                </button>
                            </div>
                        </form>
                    </motion.div>
                </div>
            )}

            {/* Campaign Report Modal */}
            {selectedReportCampaign && (
                <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4 z-50">
                    <motion.div 
                        initial={{ opacity: 0, scale: 0.95 }}
                        animate={{ opacity: 1, scale: 1 }}
                        className="bg-white rounded-3xl shadow-xl w-full max-w-lg overflow-hidden border border-slate-100"
                    >
                        <div className="flex justify-between items-center p-6 border-b border-slate-100 bg-gradient-to-r from-slate-50 to-white">
                            <div>
                                <h3 className="font-bold text-slate-900 text-lg flex items-center gap-2">
                                    <BarChart className="w-5 h-5 text-indigo-600" />
                                    Campaign Report
                                </h3>
                                <p className="text-xs text-slate-500 mt-0.5 font-medium">{campaignReportData?.campaign_name || 'Loading details...'}</p>
                            </div>
                            <button onClick={() => { setSelectedReportCampaign(null); setCampaignReportData(null); }} className="text-slate-400 hover:text-red-500 transition-colors bg-slate-50 hover:bg-red-50 p-1.5 rounded-xl border border-slate-100">
                                <X size={20} />
                            </button>
                        </div>
                        
                        {campaignReportLoading ? (
                            <div className="p-12 text-center text-slate-500 font-semibold flex flex-col items-center justify-center gap-2">
                                <div className="w-8 h-8 border-4 border-indigo-600 border-t-transparent rounded-full animate-spin"></div>
                                Loading campaign stats...
                            </div>
                        ) : campaignReportData ? (
                            <div className="p-6 space-y-6 max-h-[80vh] overflow-y-auto">
                                {/* Total Metrics Grid */}
                                <div className="grid grid-cols-3 gap-3">
                                    <div className="bg-slate-50 p-4 rounded-2xl border border-slate-100 text-center">
                                        <span className="text-[10px] uppercase font-bold tracking-wider text-slate-400 block mb-1">Total Leads</span>
                                        <span className="text-2xl font-black text-slate-800">{campaignReportData.total_leads}</span>
                                    </div>
                                    <div className="bg-emerald-50/50 p-4 rounded-2xl border border-emerald-100/50 text-center">
                                        <span className="text-[10px] uppercase font-bold tracking-wider text-emerald-600 block mb-1">Converted</span>
                                        <span className="text-2xl font-black text-emerald-700">{campaignReportData.converted_leads}</span>
                                        <span className="text-[9px] block text-emerald-600 font-bold mt-0.5">
                                            {campaignReportData.total_leads > 0 
                                                ? `${Math.round((campaignReportData.converted_leads / campaignReportData.total_leads) * 100)}% Rate`
                                                : '0% Rate'}
                                        </span>
                                    </div>
                                    <div className="bg-rose-50/50 p-4 rounded-2xl border border-rose-100/50 text-center">
                                        <span className="text-[10px] uppercase font-bold tracking-wider text-rose-600 block mb-1">Lost / Junk</span>
                                        <span className="text-2xl font-black text-rose-700">{campaignReportData.lost_leads}</span>
                                        <span className="text-[9px] block text-rose-600 font-bold mt-0.5">
                                            {campaignReportData.total_leads > 0 
                                                ? `${Math.round((campaignReportData.lost_leads / campaignReportData.total_leads) * 100)}% Rate`
                                                : '0% Rate'}
                                        </span>
                                    </div>
                                </div>

                                {/* Active vs Revenue info */}
                                <div className="grid grid-cols-2 gap-4">
                                    <div className="bg-indigo-50/30 p-4 rounded-2xl border border-indigo-100/50">
                                        <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-2">Revenue Generated</h4>
                                        <p className="text-2xl font-extrabold text-indigo-700">₹{campaignReportData.revenue.toLocaleString('en-IN')}</p>
                                        <p className="text-[10px] text-indigo-600 font-semibold mt-1">Based on student receipts</p>
                                    </div>
                                    <div className="bg-amber-50/30 p-4 rounded-2xl border border-amber-100/50">
                                        <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-2">Active Pipeline leads</h4>
                                        <p className="text-2xl font-extrabold text-amber-700">{campaignReportData.active_leads}</p>
                                        <p className="text-[10px] text-amber-600 font-semibold mt-1">Leads currently in follow-ups</p>
                                    </div>
                                </div>

                                {/* Stage breakdown chart/bars */}
                                <div className="space-y-3 pt-3 border-t border-slate-100">
                                    <h4 className="text-xs font-bold text-slate-700 uppercase tracking-wider mb-3">Pipeline Stages Distribution</h4>
                                    {campaignReportData.stages_breakdown?.length > 0 ? (
                                        <div className="space-y-2.5">
                                            {campaignReportData.stages_breakdown.map((stage, idx) => {
                                                const pct = campaignReportData.total_leads > 0 
                                                    ? Math.round((stage.count / campaignReportData.total_leads) * 100)
                                                    : 0;
                                                return (
                                                    <div key={idx} className="space-y-1">
                                                        <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                                                            <span className="flex items-center gap-1.5">
                                                                <span className="w-1.5 h-1.5 rounded-full bg-indigo-500" />
                                                                {stage.name}
                                                            </span>
                                                            <span>{stage.count} {stage.count === 1 ? 'lead' : 'leads'} ({pct}%)</span>
                                                        </div>
                                                        <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
                                                            <div 
                                                                className="h-full bg-indigo-500 rounded-full transition-all duration-500"
                                                                style={{ width: `${pct}%` }}
                                                            />
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    ) : (
                                        <p className="text-xs text-slate-400 italic">No stage mapping records found.</p>
                                    )}
                                </div>
                            </div>
                        ) : (
                            <div className="p-8 text-center text-slate-400">No report data returned.</div>
                        )}
                        <div className="p-5 border-t border-slate-100 bg-slate-50/50 flex justify-end">
                            <button 
                                onClick={() => { setSelectedReportCampaign(null); setCampaignReportData(null); }}
                                className="px-5 py-2.5 bg-slate-800 hover:bg-slate-900 text-white font-bold rounded-2xl text-xs transition-colors shadow-sm"
                            >
                                Close Report
                            </button>
                        </div>
                    </motion.div>
                </div>
            )}

            {/* KPI Leads / Recordings Popup Modal */}
            {activePopupType && (
                <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4 z-50 animate-fadeIn">
                    <motion.div 
                        initial={{ opacity: 0, scale: 0.95 }}
                        animate={{ opacity: 1, scale: 1 }}
                        className="bg-white rounded-3xl shadow-2xl w-full max-w-5xl overflow-hidden border border-slate-100 flex flex-col max-h-[85vh]"
                    >
                        {/* Modal Header */}
                        <div className="flex justify-between items-center p-6 border-b border-slate-100 bg-gradient-to-r from-slate-50 to-white">
                            <div>
                                <h3 className="font-bold text-slate-900 text-lg flex items-center gap-2">
                                    {activePopupType === 'talk_time' ? (
                                        <>
                                            <Clock className="w-5 h-5 text-indigo-600" />
                                            Call Recordings Report
                                        </>
                                    ) : (
                                        <>
                                            <Users className="w-5 h-5 text-indigo-600" />
                                            {activePopupType === 'assigned' && 'Assigned Leads List'}
                                            {activePopupType === 'contacted' && 'Contacted Leads List'}
                                            {activePopupType === 'converted' && 'Converted Leads List'}
                                        </>
                                    )}
                                </h3>
                                <p className="text-xs text-slate-500 mt-0.5 font-medium">
                                    {activePopupType === 'talk_time' 
                                        ? 'View and listen to call recordings for the selected team/duration.' 
                                        : `Showing matching leads for this KPI card (${popupTotalCount} total).`}
                                </p>
                                <div className="flex flex-wrap items-center gap-1.5 mt-2">
                                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Scope:</span>
                                    <span className="px-2 py-0.5 text-[9px] font-bold rounded bg-indigo-50 text-indigo-700 border border-indigo-100 uppercase">
                                        Card: {activePopupType}
                                    </span>
                                    {(popupSearch || popupSalesRep || popupSection || popupCampaign || popupStartDate || popupEndDate) ? (
                                        <>
                                            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider ml-1">Filters:</span>
                                            {popupSearch && (
                                                <span className="px-2 py-0.5 text-[9px] font-bold rounded bg-slate-100 text-slate-700 border border-slate-200">
                                                    Search: "{popupSearch}"
                                                </span>
                                            )}
                                            {popupSalesRep && (
                                                <span className="px-2 py-0.5 text-[9px] font-bold rounded bg-slate-100 text-slate-700 border border-slate-200 uppercase">
                                                    Rep: {popupSalesRep === 'unassigned' ? 'Unassigned' : salesUsers.find(u => u.id.toString() === popupSalesRep.toString())?.name || popupSalesRep}
                                                </span>
                                            )}
                                            {popupSection && (
                                                <span className="px-2 py-0.5 text-[9px] font-bold rounded bg-slate-100 text-slate-700 border border-slate-200 uppercase">
                                                    Section: {popupSection === 'REGULAR' ? 'Regular' : 'Career Academy'}
                                                </span>
                                            )}
                                            {popupCampaign && (
                                                <span className="px-2 py-0.5 text-[9px] font-bold rounded bg-slate-100 text-slate-700 border border-slate-200 uppercase">
                                                    Campaign: {campaigns.find(c => c.id.toString() === popupCampaign.toString())?.name || popupCampaign}
                                                </span>
                                            )}
                                            {(popupStartDate || popupEndDate) && (
                                                <span className="px-2 py-0.5 text-[9px] font-bold rounded bg-slate-100 text-slate-700 border border-slate-200 uppercase">
                                                    Date: {popupStartDate || '*'} to {popupEndDate || '*'}
                                                </span>
                                            )}
                                        </>
                                    ) : (
                                        <span className="text-[9px] text-slate-400 font-semibold italic ml-1">No additional filters applied</span>
                                    )}
                                </div>
                            </div>
                            <button 
                                onClick={() => { setActivePopupType(null); setPopupLeads([]); }} 
                                className="text-slate-400 hover:text-red-500 transition-colors bg-slate-50 hover:bg-red-50 p-1.5 rounded-xl border border-slate-100"
                            >
                                <X size={20} />
                            </button>
                        </div>

                        {/* Modal Content */}
                        <div className="flex-1 overflow-y-auto p-6 min-h-[300px]">
                            {/* Popup Filters */}
                            <div className="bg-slate-50 p-4 rounded-2xl border border-slate-100 mb-4 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3 animate-fadeIn">
                                {/* Search */}
                                <div className="relative flex items-center bg-white border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20 shadow-2xs">
                                    <Search className="text-slate-400 w-3.5 h-3.5 mr-1.5 flex-shrink-0" />
                                    <input
                                        type="text"
                                        placeholder="Search name / phone..."
                                        value={popupSearch}
                                        onChange={(e) => { setPopupSearch(e.target.value); setPopupPage(1); }}
                                        className="w-full bg-transparent outline-none text-xs text-slate-700 placeholder-slate-400 font-medium"
                                    />
                                </div>

                                {/* Assigned Sales Rep */}
                                <div className="flex items-center bg-white border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20 shadow-2xs">
                                    <Users className="text-slate-400 w-3.5 h-3.5 mr-1.5 flex-shrink-0" />
                                    <select 
                                        value={popupSalesRep}
                                        onChange={(e) => { setPopupSalesRep(e.target.value); setPopupPage(1); }}
                                        className="bg-transparent text-xs font-semibold text-indigo-700 outline-none cursor-pointer w-full"
                                    >
                                        <option value="" className="text-slate-900 bg-white">All Sales Reps</option>
                                        <option value="unassigned" className="text-slate-900 bg-white">Unassigned Leads</option>
                                        {salesUsers.map(user => (
                                            <option key={user.id} value={user.id} className="text-slate-900 bg-white">
                                                {user.name || (user.first_name ? `${user.first_name} ${user.last_name || ''}`.trim() : user.username || `User #${user.id}`)}
                                            </option>
                                        ))}
                                    </select>
                                </div>

                                {/* Section Filter */}
                                <div className="flex items-center bg-white border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20 shadow-2xs">
                                    <Layers className="text-slate-400 w-3.5 h-3.5 mr-1.5 flex-shrink-0" />
                                    <select
                                        value={popupSection}
                                        onChange={(e) => {
                                            const newSection = e.target.value;
                                            setPopupSection(newSection);
                                            if (newSection && popupCampaign) {
                                                const selectedCamp = campaigns.find(c => String(c.id) === String(popupCampaign));
                                                if (!selectedCamp || (selectedCamp.section || '').toUpperCase() !== newSection.toUpperCase()) {
                                                    setPopupCampaign('');
                                                }
                                            }
                                            setPopupPage(1);
                                        }}
                                        className="bg-transparent text-xs font-semibold text-indigo-700 outline-none cursor-pointer w-full"
                                    >
                                        <option value="" className="text-slate-900 bg-white">All Sections</option>
                                        <option value="REGULAR" className="text-slate-900 bg-white">Regular</option>
                                        <option value="CAREER_ACADEMY" className="text-slate-900 bg-white">Career Academy</option>
                                    </select>
                                </div>

                                {/* Campaign Filter */}
                                <div className="flex items-center bg-white border border-slate-200 rounded-xl px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20 shadow-2xs">
                                    <Megaphone className="text-slate-400 w-3.5 h-3.5 mr-1.5 flex-shrink-0" />
                                    <select
                                        value={popupCampaign}
                                        onChange={(e) => { setPopupCampaign(e.target.value); setPopupPage(1); }}
                                        className="bg-transparent text-xs font-semibold text-indigo-700 outline-none cursor-pointer w-full"
                                    >
                                        <option value="" className="text-slate-900 bg-white">All Campaigns</option>
                                        {popupSectionFilteredCampaigns.map(c => (
                                            <option key={c.id} value={c.id} className="text-slate-900 bg-white">{c.name}</option>
                                        ))}
                                    </select>
                                </div>

                                {/* Date Filters */}
                                <div className="flex items-center justify-between bg-white border border-slate-200 rounded-xl px-2 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20 shadow-2xs">
                                    <Calendar className="text-slate-400 w-3.5 h-3.5 mr-1 flex-shrink-0" />
                                    <input 
                                        type="date" 
                                        value={popupStartDate} 
                                        onChange={(e) => { setPopupStartDate(e.target.value); setPopupPage(1); }} 
                                        className="w-[90px] text-[10px] outline-none bg-transparent text-slate-700 font-medium cursor-pointer" 
                                    />
                                    <span className="text-slate-400 text-[10px] px-1 font-bold">to</span>
                                    <input 
                                        type="date" 
                                        value={popupEndDate} 
                                        onChange={(e) => { setPopupEndDate(e.target.value); setPopupPage(1); }} 
                                        className="w-[90px] text-[10px] outline-none bg-transparent text-slate-700 font-medium cursor-pointer" 
                                    />
                                </div>
                            </div>

                            {/* Clear Filters Indicator */}
                            {(popupSearch || popupSalesRep || popupCampaign || popupSection || popupStartDate || popupEndDate) && (
                                <div className="flex justify-end mb-4 animate-fadeIn">
                                    <button
                                        onClick={() => {
                                            setPopupSearch('');
                                            setPopupSalesRep('');
                                            setPopupCampaign('');
                                            setPopupSection('');
                                            setPopupStartDate('');
                                            setPopupEndDate('');
                                            setPopupPage(1);
                                        }}
                                        className="text-indigo-650 hover:text-indigo-800 text-[11px] font-bold flex items-center gap-1 bg-indigo-50 hover:bg-indigo-100/80 px-3.5 py-1.5 rounded-xl transition-all border border-indigo-100 shadow-2xs hover:shadow-xs active:scale-[0.98]"
                                    >
                                        Clear Popup Filters
                                    </button>
                                </div>
                            )}

                            {popupLoading ? (
                                <div className="flex flex-col items-center justify-center h-64 gap-3 text-slate-500 font-semibold">
                                    <div className="w-8 h-8 border-4 border-indigo-600 border-t-transparent rounded-full animate-spin"></div>
                                    Loading details...
                                </div>
                            ) : popupLeads.length === 0 ? (
                                <div className="flex flex-col items-center justify-center h-64 text-slate-400 gap-2">
                                    <p className="font-semibold text-sm">No records found.</p>
                                    <p className="text-xs">No records matched the active filters.</p>
                                </div>
                            ) : activePopupType === 'talk_time' ? (
                                /* Talk Time Recordings Table */
                                <div className="overflow-x-auto rounded-xl border border-slate-100">
                                    <table className="w-full text-left border-collapse text-xs">
                                        <thead>
                                            <tr className="bg-slate-50 text-slate-500 uppercase tracking-wider font-semibold">
                                                <th className="px-5 py-3.5">Lead Name</th>
                                                <th className="px-5 py-3.5">Lead Created</th>
                                                <th className="px-5 py-3.5">Called Date</th>
                                                <th className="px-5 py-3.5">Sales Rep</th>
                                                <th className="px-5 py-3.5">Duration</th>
                                                <th className="px-5 py-3.5">Call Type</th>
                                                <th className="px-5 py-3.5">Audio Recording</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-100 text-slate-700">
                                            {popupLeads.map((item) => {
                                                const leadCreatedDate = item.student_created_at 
                                                    ? new Date(item.student_created_at).toLocaleDateString('en-IN', { day: '2-digit', month: '2-digit', year: 'numeric' })
                                                    : '-';
                                                const calledDate = item.date 
                                                    ? new Date(item.date).toLocaleString('en-IN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: true })
                                                    : '-';
                                                
                                                // Dynamic Audio URL resolver
                                                const rawAudio = item.recording_file_or_url || item.audio_recording || item.recording_url;
                                                const audioUrl = rawAudio
                                                    ? (rawAudio.startsWith('http') 
                                                        ? rawAudio 
                                                        : (window.location.origin.includes('localhost') 
                                                            ? `http://localhost:8000${rawAudio}` 
                                                            : `${window.location.origin}${rawAudio}`))
                                                    : null;

                                                const isIncoming = (item.call_direction || 'OUTGOING').toUpperCase() === 'INCOMING';
                                                const isMatched = item.is_matched !== false && (item.student || item.student_id);

                                                return (
                                                    <tr key={item.id} className="hover:bg-slate-50/50 transition-colors">
                                                        <td className="px-5 py-3 font-semibold text-slate-900">
                                                            <div className="flex items-center gap-1.5">
                                                                <span>{item.student_name || 'Unknown / Unmatched'}</span>
                                                                {!isMatched && (
                                                                    <span className="px-1.5 py-0.5 text-[9px] bg-slate-100 text-slate-600 rounded font-medium border border-slate-200">
                                                                        Unmatched
                                                                    </span>
                                                                )}
                                                            </div>
                                                            {item.student_phone && (
                                                                <span className="block text-[10px] text-slate-400 font-normal mt-0.5">{item.student_phone}</span>
                                                            )}
                                                        </td>
                                                        <td className="px-5 py-3 text-slate-600 font-medium">{leadCreatedDate}</td>
                                                        <td className="px-5 py-3 text-slate-600 font-medium">{calledDate}</td>
                                                        <td className="px-5 py-3 text-slate-600 font-medium">
                                                            {item.author_name ? `${item.author_name} ${item.author_last_name || ''}`.trim() : 'System'}
                                                        </td>
                                                        <td className="px-5 py-3 font-semibold text-indigo-600">{item.formatted_call_duration || '0s'}</td>
                                                        <td className="px-5 py-3">
                                                            <div className="flex flex-col gap-1 items-start">
                                                                <span className={`px-2 py-0.5 text-[9px] font-bold rounded-md uppercase tracking-wider ${
                                                                    isIncoming ? 'bg-blue-50 text-blue-600 border border-blue-100' : 'bg-emerald-50 text-emerald-600 border border-emerald-100'
                                                                }`}>
                                                                    {isIncoming ? 'INCOMING' : 'OUTGOING'}
                                                                </span>
                                                                <span className={`text-[9px] font-semibold ${
                                                                    item.call_status === 'CONNECTED' ? 'text-emerald-600' : 'text-rose-600'
                                                                }`}>
                                                                    {item.call_status || 'CONNECTED'}
                                                                </span>
                                                            </div>
                                                        </td>
                                                        <td className="px-5 py-3">
                                                            {audioUrl ? (
                                                                <audio controls preload="none" src={audioUrl} className="h-7 w-48 rounded-md bg-slate-50" />
                                                            ) : (
                                                                <span className="text-[10px] text-slate-400 italic">No recording</span>
                                                            )}
                                                        </td>
                                                    </tr>
                                                );
                                            })}
                                        </tbody>
                                    </table>
                                </div>
                            ) : (
                                /* Leads list Table */
                                <div className="overflow-x-auto rounded-xl border border-slate-100">
                                    <table className="w-full text-left border-collapse text-xs">
                                        <thead>
                                            <tr className="bg-slate-50 text-slate-500 uppercase tracking-wider font-semibold">
                                                <th className="px-5 py-3.5">Lead Name & ID</th>
                                                <th className="px-5 py-3.5">Contact Info</th>
                                                <th className="px-5 py-3.5">Assigned To</th>
                                                <th className="px-5 py-3.5">Status</th>
                                                <th className="px-5 py-3.5">Available time</th>
                                                <th className="px-5 py-3.5">Date Created</th>
                                                <th className="px-5 py-3.5 text-right">Actions</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-100 text-slate-700">
                                            {popupLeads.map((lead) => {
                                                const createdDate = lead.created_at 
                                                    ? new Date(lead.created_at).toLocaleDateString('en-IN', { day: '2-digit', month: '2-digit', year: 'numeric' })
                                                    : '-';
                                                
                                                return (
                                                    <tr key={lead.id} className="hover:bg-slate-50/50 transition-colors">
                                                        <td className="px-5 py-3 font-semibold text-slate-900">
                                                            {lead.first_name} {lead.last_name}
                                                            <span className="block text-[10px] text-slate-400 font-normal mt-0.5">{lead.crm_student_id}</span>
                                                        </td>
                                                        <td className="px-5 py-3">
                                                            <span className="font-medium">{lead.mobile || '-'}</span>
                                                            <span className="block text-[10px] text-slate-400 mt-0.5">{lead.email || '-'}</span>
                                                        </td>
                                                        <td className="px-5 py-3 font-medium text-slate-600">
                                                            {lead.assigned_to_name || lead.assigned_to?.username || 'Unassigned'}
                                                        </td>
                                                        <td className="px-5 py-3">
                                                            <span className="px-2 py-0.5 text-[9px] font-bold rounded-md bg-slate-100 text-slate-600 uppercase tracking-wider">
                                                                {lead.lead_status_display || (lead.lead_stage_id != null ? pipelineStages[lead.lead_stage_id] : null) || pipelineStages[lead.lead_status] || lead.lead_status || 'NEW'}
                                                            </span>
                                                        </td>
                                                        <td className="px-5 py-3 text-slate-500 font-medium">{lead.preferred_contact_time || '—'}</td>
                                                        <td className="px-5 py-3 text-slate-500 font-medium">{createdDate}</td>
                                                        <td className="px-5 py-3 text-right">
                                                            <button 
                                                                onClick={() => {
                                                                    onLeadClick && onLeadClick(lead);
                                                                    setActivePopupType(null);
                                                                }}
                                                                className="px-3 py-1.5 bg-indigo-50 hover:bg-indigo-100 text-indigo-600 rounded-lg text-[10px] font-bold transition-all"
                                                            >
                                                                View Profile
                                                            </button>
                                                        </td>
                                                    </tr>
                                                );
                                            })}
                                        </tbody>
                                    </table>
                                </div>
                            )}
                        </div>

                        {/* Modal Footer / Pagination */}
                        <div className="p-5 border-t border-slate-100 bg-slate-50 flex items-center justify-between">
                            <span className="text-xs text-slate-500 font-medium">
                                Showing page <span className="font-semibold text-slate-800">{popupPage}</span> (Total records: {popupTotalCount})
                            </span>
                            <div className="flex gap-2">
                                <button 
                                    onClick={() => handlePopupPageChange(Math.max(1, popupPage - 1))}
                                    disabled={popupPage === 1 || popupLoading}
                                    className="px-4 py-2 bg-white border border-slate-200 rounded-xl text-[10px] font-bold text-slate-700 disabled:opacity-50 transition-colors hover:bg-slate-50 shadow-xs"
                                >
                                    Previous
                                </button>
                                <button 
                                    onClick={() => handlePopupPageChange(popupPage + 1)}
                                    disabled={popupLeads.length < 20 || popupLoading}
                                    className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-[10px] font-bold disabled:opacity-50 transition-colors shadow-sm"
                                >
                                    Next
                                </button>
                            </div>
                        </div>
                    </motion.div>
                </div>
            )}

            {/* Assign as Task Modal */}
            {showAssignTaskModal && (
                <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4">
                    <motion.div
                        initial={{ opacity: 0, scale: 0.95 }}
                        animate={{ opacity: 1, scale: 1 }}
                        exit={{ opacity: 0, scale: 0.95 }}
                        className="bg-white rounded-2xl shadow-xl w-full max-w-lg overflow-hidden flex flex-col max-h-[90vh]"
                    >
                        <div className="p-4 border-b border-slate-100 flex justify-between items-center bg-slate-50">
                            <h3 className="font-bold text-slate-800 flex items-center gap-2">
                                <CheckSquare className="text-indigo-600" size={18} />
                                Assign as Task
                            </h3>
                            <button
                                onClick={() => {
                                    if (creatingTask) return;
                                    setShowAssignTaskModal(false);
                                    setTransferOwnership(false);
                                }}
                                className="text-slate-400 hover:text-slate-600"
                            >
                                <X size={20} />
                            </button>
                        </div>
                        <div className="p-6 overflow-y-auto space-y-4">
                            {taskError && (
                                <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-700 flex items-center gap-2">
                                    <AlertCircle size={14} />
                                    {taskError}
                                </div>
                            )}

                            {/* Task Name */}
                            <div>
                                <label className="text-xs font-semibold text-slate-700 block mb-1.5">
                                    Task Name *
                                </label>
                                <input
                                    type="text"
                                    placeholder="e.g. Follow-up - Not Answering Leads"
                                    value={taskName}
                                    onChange={(e) => setTaskName(e.target.value)}
                                    disabled={creatingTask}
                                    className="w-full px-3 py-2 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-sm text-slate-800 shadow-sm"
                                />
                            </div>

                            {/* Selected Leads */}
                            <div>
                                <div className="flex justify-between items-center mb-1.5">
                                    <label className="text-xs font-semibold text-slate-700">
                                        Selected Leads ({selectedLeads.length})
                                    </label>
                                    {canTransferOwnership && transferOwnership ? (
                                        <span className="text-[11px] font-semibold text-amber-600">Ownership will move to the assignee</span>
                                    ) : (
                                        <span className="text-[11px] text-slate-400">Original ownership remains intact</span>
                                    )}
                                </div>
                                <div className="max-h-40 overflow-y-auto border border-slate-200 rounded-lg p-2.5 bg-slate-50 divide-y divide-slate-100 space-y-1">
                                    {selectedLeads.map(leadId => {
                                        const lead = leads.find(s => s.id === leadId) || leadCache[leadId];
                                        return (
                                            <div key={leadId} className="flex items-center justify-between py-1 text-xs">
                                                <span className="font-semibold text-slate-800">
                                                    {lead ? `${lead.first_name || ''} ${lead.last_name || ''}`.trim() || `Lead #${leadId}` : `Lead #${leadId}`}
                                                </span>
                                                <span className="font-mono text-[10px] text-slate-500 bg-white px-2 py-0.5 rounded border border-slate-200">
                                                    {lead?.crm_student_id || `#${leadId}`}
                                                </span>
                                            </div>
                                        );
                                    })}
                                </div>
                            </div>

                            {/* Assign to BDE Executive */}
                            <div>
                                <label className="text-xs font-semibold text-slate-700 block mb-1.5">
                                    Assign to BDE Executive *
                                </label>
                                <select
                                    className="w-full px-3 py-2 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-sm text-slate-700 shadow-sm appearance-none"
                                    value={taskAssignee}
                                    onChange={(e) => setTaskAssignee(e.target.value)}
                                    disabled={creatingTask}
                                >
                                    <option value="">Select BDE executive...</option>
                                    {salesUsers.map(u => (
                                        <option key={u.id} value={u.id}>
                                            {u.name || `${u.first_name || ''} ${u.last_name || ''}`.trim() || u.username}
                                        </option>
                                    ))}
                                </select>
                            </div>

                            {canTransferOwnership && (
                                <TransferOwnershipOption
                                    checked={transferOwnership}
                                    onChange={setTransferOwnership}
                                    disabled={creatingTask}
                                />
                            )}

                            <div className="flex justify-end gap-3 pt-3 border-t border-slate-100">
                                <button
                                    type="button"
                                    onClick={() => { setShowAssignTaskModal(false); setTransferOwnership(false); }}
                                    disabled={creatingTask}
                                    className="px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-lg transition-colors"
                                >
                                    Cancel
                                </button>
                                <button
                                    type="button"
                                    onClick={handleCreateLeadTask}
                                    disabled={creatingTask || !taskName.trim() || !taskAssignee || selectedLeads.length === 0}
                                    className={`px-4 py-2 text-xs font-semibold text-white rounded-lg transition-colors ${taskName.trim() && taskAssignee && !creatingTask && selectedLeads.length > 0
                                        ? 'bg-indigo-600 hover:bg-indigo-700 shadow-sm'
                                        : 'bg-indigo-300 cursor-not-allowed'
                                        }`}
                                >
                                    {creatingTask ? 'Creating Task...' : 'Create Task'}
                                </button>
                            </div>
                        </div>
                    </motion.div>
                </div>
            )}
        </div>
    );
};

export default CRMCampaigns;
