import React, { useState, useEffect } from 'react';
import {
  StyleSheet, FlatList, ActivityIndicator,
  TouchableOpacity, Alert, Text, View, useColorScheme, StatusBar
} from 'react-native';
import { FontAwesome5 } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import client from '../src/api/client';
import { loadVerifiedUser } from '../src/auth/userClaims';
import AsyncStorage from '@react-native-async-storage/async-storage';

const MENTOR_SIDE_ROLES = ['MENTOR', 'ACADEMIC', 'ACADEMIC_COORDINATOR', 'TEACHER', 'STUDENT'];

export default function AllTasksScreen() {
  const colorScheme = useColorScheme();
  const isDark = colorScheme === 'dark';
  const insets = useSafeAreaInsets();
  const router = useRouter();

  const [loading, setLoading] = useState(true);
  const [tasks, setTasks] = useState<any[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  // The API pages results (20 per page); next page to request on "Load more", null when done
  const [nextPage, setNextPage] = useState<number | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  // Managers on the sales side can switch to their team's follow-ups. Everyone else always sees only their own.
  const [canViewTeam, setCanViewTeam] = useState(false);
  const [scope, setScope] = useState<'MINE' | 'TEAM'>('MINE');

  useEffect(() => {
    (async () => {
      try {
        const cached = await loadVerifiedUser();
        setCanViewTeam(Boolean(cached?.is_manager) && !MENTOR_SIDE_ROLES.includes(cached?.role));
      } catch {
        setCanViewTeam(false);
      }
    })();
  }, []);

  useEffect(() => {
    fetchTasks(1);
  }, [scope]);

  const fetchTasks = async (page: number = 1) => {
    try {
      if (page > 1) setLoadingMore(true); else setLoading(true);
      const params: any = {
        status: 'PENDING',
        ordering: 'due_date',
        page,
      };
      if (scope === 'MINE') params.assigned_to_me = 'true';
      const res = await client.get('/crm/tasks/', { params });
      const data = res.data?.results || res.data || [];
      setTasks(prev => (page > 1 ? [...prev, ...data] : data));
      setNextPage(res.data?.next ? page + 1 : null);
    } catch (e) {
      console.log('Failed to fetch all tasks:', e);
      Alert.alert('Error', 'Failed to load follow-ups.');
    } finally {
      setLoading(false);
      setLoadingMore(false);
      setRefreshing(false);
    }
  };

  const completeTask = async (taskId: string) => {
    try {
      await client.patch(`/crm/tasks/${taskId}/`, { status: 'COMPLETED' });
      // Remove task locally to animate out
      setTasks(prev => prev.filter(t => t.id !== taskId));
    } catch (err) {
      console.error('Failed to complete task:', err);
      Alert.alert('Error', 'Failed to mark task as completed.');
    }
  };

  const renderTaskItem = ({ item }: { item: any }) => (
    <TouchableOpacity 
      style={[styles.taskCard, isDark && styles.darkCard]}
      onPress={() => {
        if (item.student) {
          router.push(`/lead-details?leadId=${item.student}` as any);
        }
      }}
    >
      <View style={{ flex: 1 }}>
        <Text style={[styles.taskTitle, isDark && styles.darkText]} numberOfLines={2}>
          {item.title}
        </Text>
        {(item.notes || item.description) ? (
          <Text style={styles.taskDesc} numberOfLines={2}>
            {item.notes || item.description}
          </Text>
        ) : null}
        <View style={styles.taskMetaRow}>
          <View style={styles.dateBadge}>
            <FontAwesome5 name="clock" size={10} color="#F59E0B" />
            <Text style={styles.dateText}>
              {item.due_date ? new Date(item.due_date).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'No due date'}
            </Text>
          </View>
          {item.student_name ? (
            <View style={styles.leadBadge}>
              <FontAwesome5 name="user" size={10} color="#3B82F6" />
              <Text style={styles.leadText}>{item.student_name}</Text>
            </View>
          ) : null}
          {scope === 'TEAM' && item.assigned_to_name ? (
            <View style={styles.assigneeBadge}>
              <FontAwesome5 name="user-tie" size={10} color="#4B5563" />
              <Text style={styles.assigneeText}>{item.assigned_to_name}</Text>
            </View>
          ) : null}
        </View>
      </View>
      
      <TouchableOpacity 
        style={styles.checkButton} 
        onPress={() => completeTask(item.id)}
      >
        <FontAwesome5 name="check-circle" size={24} color="#10B981" />
      </TouchableOpacity>
    </TouchableOpacity>
  );

  return (
    <View style={[styles.container, isDark && styles.darkBg, { paddingTop: insets.top }]}>
      <StatusBar barStyle={isDark ? 'light-content' : 'dark-content'} />
      
      {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity style={styles.backButton} onPress={() => router.back()}>
          <FontAwesome5 name="arrow-left" size={16} color={isDark ? '#F3F4F6' : '#1F2937'} />
        </TouchableOpacity>
        <Text style={[styles.headerTitle, isDark && styles.darkText]}>All Follow-ups</Text>
        <View style={{ width: 32 }} />
      </View>

      {canViewTeam ? (
        <View style={[styles.scopeToggle, isDark && styles.darkCard]}>
          {(['MINE', 'TEAM'] as const).map((s) => (
            <TouchableOpacity
              key={s}
              style={[styles.scopeOption, scope === s && styles.scopeOptionActive]}
              onPress={() => { if (scope !== s) { setTasks([]); setScope(s); } }}
            >
              <Text style={[styles.scopeText, scope === s && styles.scopeTextActive]}>
                {s === 'MINE' ? 'My tasks' : 'Team tasks'}
              </Text>
            </TouchableOpacity>
          ))}
        </View>
      ) : null}

      {loading && tasks.length === 0 ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color="#FFB800" />
        </View>
      ) : (
        <FlatList
          data={tasks}
          keyExtractor={(item) => item.id.toString()}
          renderItem={renderTaskItem}
          contentContainerStyle={styles.listContent}
          refreshing={refreshing}
          onRefresh={() => {
            setRefreshing(true);
            fetchTasks(1);
          }}
          ListFooterComponent={
            nextPage ? (
              <TouchableOpacity
                onPress={() => fetchTasks(nextPage)}
                disabled={loadingMore}
                style={styles.loadMoreButton}
              >
                {loadingMore
                  ? <ActivityIndicator size="small" color="#FFB800" />
                  : <Text style={styles.loadMoreText}>Load more</Text>}
              </TouchableOpacity>
            ) : null
          }
          ListEmptyComponent={
            <View style={styles.emptyContainer}>
              <FontAwesome5 name="check-double" size={48} color="#10B981" style={{ marginBottom: 16 }} />
              <Text style={[styles.emptyText, isDark && styles.darkText]}>All caught up!</Text>
              <Text style={styles.emptySubText}>No pending follow-ups found.</Text>
            </View>
          }
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#F9FAFB',
  },
  darkBg: {
    backgroundColor: '#111827',
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: '#E5E7EB',
  },
  backButton: {
    padding: 8,
  },
  headerTitle: {
    fontSize: 16,
    fontWeight: '900',
    color: '#1F2937',
    letterSpacing: 0.5,
  },
  center: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
  },
  listContent: {
    padding: 16,
    paddingBottom: 40,
  },
  taskCard: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    padding: 16,
    marginBottom: 12,
    borderWidth: 1,
    borderColor: '#E5E7EB',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 1 },
    shadowOpacity: 0.02,
    shadowRadius: 3,
    elevation: 1,
  },
  darkCard: {
    backgroundColor: '#1F2937',
    borderColor: '#374151',
  },
  taskTitle: {
    fontSize: 14,
    fontWeight: '800',
    color: '#1F2937',
    marginBottom: 4,
  },
  darkText: {
    color: '#F3F4F6',
  },
  taskDesc: {
    fontSize: 12,
    color: '#6B7280',
    marginBottom: 8,
  },
  taskMetaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
    marginTop: 4,
  },
  dateBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FEF3C7',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
  },
  dateText: {
    fontSize: 10,
    fontWeight: '700',
    color: '#D97706',
    marginLeft: 4,
  },
  leadBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#EFF6FF',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
  },
  leadText: {
    fontSize: 10,
    fontWeight: '700',
    color: '#2563EB',
    marginLeft: 4,
  },
  checkButton: {
    padding: 8,
    marginLeft: 12,
  },
  assigneeBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#F3F4F6',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
  },
  assigneeText: {
    fontSize: 10,
    fontWeight: '700',
    color: '#4B5563',
    marginLeft: 4,
  },
  scopeToggle: {
    flexDirection: 'row',
    marginHorizontal: 16,
    marginTop: 12,
    padding: 4,
    borderRadius: 12,
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#E5E7EB',
  },
  scopeOption: {
    flex: 1,
    paddingVertical: 8,
    borderRadius: 8,
    alignItems: 'center',
  },
  scopeOptionActive: {
    backgroundColor: '#FFB800',
  },
  scopeText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#6B7280',
  },
  scopeTextActive: {
    color: '#111827',
  },
  loadMoreButton: {
    paddingVertical: 14,
    alignItems: 'center',
  },
  loadMoreText: {
    fontSize: 13,
    fontWeight: '800',
    color: '#D97706',
  },
  emptyContainer: {
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 80,
  },
  emptyText: {
    fontSize: 16,
    fontWeight: '800',
    color: '#1F2937',
    marginBottom: 4,
  },
  emptySubText: {
    fontSize: 12,
    color: '#6B7280',
  },
});
