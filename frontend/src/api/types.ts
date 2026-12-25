// Types mirror docs/api-contract.md. Keep them in sync with the contract, not with guesses.

// Base role; 管理员 and 终审人 are tags on top (is_manager, is_approver), see the roles-and-identity note.
export type Role = 'student' | 'advisor' | 'other'
export type Identity = 'teacher' | 'postdoc' | 'phd' | 'master' | 'undergraduate' | 'assistant'
export type MemberStatus = 'active' | 'graduated' | 'disabled'

export interface UserBrief {
  id: number
  name: string
}

export interface Me {
  modules?: string[]
  ai_mode?: 'off' | 'full' | 'ai' | 'ai-reports'
  id: number
  username: string
  name: string
  role: Role
  is_manager: boolean
  is_approver: boolean
  is_supervisor: boolean // advisor or manager
  is_superuser: boolean // the ops account: 系统管理 only, usually without a group
  codex_enabled?: boolean
  needs_email?: boolean
  two_factor_enabled?: boolean
  group: { id: number; name: string } | null
  email: string
  phone: string
  wechat: string
  research_direction: string
  identity: Identity | ''
  enrollment_year: number | null
  must_change_password: boolean
  avatar_url: string | null // the person's own picture (changes with every upload); null: the name's first character
  notice?: SiteNotice | null // the banner the ops account put up for everyone
}

// 系统管理 → 版本 → 公告. `at` changes with each new notice; no text: none on show.
export interface SiteNotice {
  text: string
  detail: string
  at: string | null
}

// 个人信息: what a person changes about themselves; name, login name and role are set by managers / ops.
export type MeUpdate = Partial<Pick<Me, 'phone' | 'wechat' | 'research_direction' | 'identity' | 'enrollment_year'>>

// Same shape as the (unexported) Query in client.ts.
export type { Query as ListQuery } from './client'

// ---- members ----

export interface Member {
  id: number
  name: string
  avatar_url: string | null
  role: Role
  is_manager: boolean
  is_approver: boolean
  identity: Identity | ''
  enrollment_year: number | null
  member_status: MemberStatus
  tags: string[]
  research_direction: string
  is_active: boolean
}

export interface MemberDetail extends Member {
  two_factor_enabled?: boolean
  username: string
  email: string
  phone: string
  wechat: string
  must_change_password: boolean
}

// Students get Member, supervisors (and the user themself) get MemberDetail.
export type MemberListItem = Member & Partial<Omit<MemberDetail, keyof Member>>

export interface MemberCreate {
  username: string
  name: string
  identity?: Identity | ''
  enrollment_year?: number | null
  tags?: string[]
  email?: string
  phone?: string
  wechat?: string
  research_direction?: string
  password: string
}

// username: managers can correct a member's login name (e.g. a student number mistyped at signup)
export type MemberUpdate = Partial<
  Pick<
    MemberDetail,
    'username' | 'name' | 'identity' | 'enrollment_year' | 'member_status' | 'tags' | 'phone' | 'wechat' | 'research_direction' | 'is_active'
  >
>

// A student who registered through the group's link and waits for a manager.
export interface PendingMember {
  id: number
  username: string
  name: string
  email: string
  date_joined: string
}

export interface Registration {
  code: string
  username: string
  name: string
  email: string
  identity?: Identity | ''
  enrollment_year?: number | null
  // the code mailed to `email`, while the site's mail is on (authApi.registration)
  email_code?: string
  password: string
}

// ---- projects ----

export interface ProjectBrief {
  id: number
  name: string
}

export type ProjectStatus = 'active' | 'closed'

export interface ProjectLog {
  id: number
  date: string
  content: string
  author: UserBrief
  created_at: string
}

export interface Project {
  id: number
  name: string
  leader: UserBrief
  members: UserBrief[]
  stage: string
  status: ProjectStatus
  description: string
  latest_log: ProjectLog | null
  // open tasks past their due date; not in the response to a create
  overdue_tasks?: number
  created_at: string
  updated_at: string
}

// 项目文件 / 阶段资料: same shape as a meeting file; url is /api/project-files/{id}/file/
export type ProjectFile = MeetingFile

export interface ProjectWrite {
  name: string
  leader_id: number
  member_ids: number[]
  stage: string
  status: ProjectStatus
  description: string
}

// ---- datasets & files ----

export type DatasetKind = 'raw' | 'script' | 'result' | 'other'

export interface Dataset {
  id: number
  code: string
  project: ProjectBrief | null
  owner: UserBrief
  name: string
  kind: DatasetKind
  description: string
  file_count: number
  total_size: number
  // current version code: SHA256 of the file list, shown as its first 12 characters
  version: string
  created_at: string
  updated_at: string
}

export interface DatasetBrief {
  id: number
  code: string
  name: string
  kind: DatasetKind
  // Only on datasets embedded in experiments / runs / reports: the version pinned when the record was
  // submitted (null for drafts and older records), and whether files were added since.
  version?: string | null
  changed?: boolean
}

export interface DatasetWrite {
  project_id: number | null
  name: string
  kind: DatasetKind
  description: string
}

export interface DataFile {
  id: number
  dataset_id: number
  name: string
  size: number
  sha256: string
  uploaded_by: UserBrief
  uploaded_at: string
  download_url: string
  preview_url?: string
  preview_kind?: 'image' | 'pdf' | 'text' | 'other'
  // in a version a submitted record pins: no longer deletable (only in a dataset's file list)
  locked?: boolean
}

export interface DatasetRunRef extends RunBrief {
  roles: ('input' | 'script' | 'output')[]
}

export interface DatasetReportRef {
  id: number
  week_start: string
  status: ReportStatus
  owner: UserBrief
}

export interface DatasetReferences {
  experiments: ExperimentBrief[]
  runs: DatasetRunRef[]
  reports: DatasetReportRef[]
}

// ---- experiments & processing runs ----

export type RecordStatus = 'draft' | 'submitted'

export interface Experiment {
  id: number
  code: string
  project: ProjectBrief | null
  owner: UserBrief
  title: string
  date: string
  equipment_item: EquipmentBrief | null
  equipment: string
  specimen: string
  specimen_items: SpecimenBrief[]
  params: Record<string, unknown>
  steps: string
  anomalies: string
  // the record's own raw data files; null only for a record still being created
  dataset: DatasetBrief | null
  // datasets linked before records held their own files (read-only in the pages)
  datasets: DatasetBrief[]
  photos: ExperimentPhoto[]
  file_count: number
  status: RecordStatus
  submitted_at: string | null
  created_at: string
  updated_at: string
}

// A scene photo or figure of an experiment; `url` opens it inline (images only).
export interface ExperimentPhoto {
  id: number
  name: string
  size: number
  uploaded_by: UserBrief
  url: string
  created_at: string
}

export interface ExperimentWrite {
  project_id?: number | null
  title: string
  date: string | null
  equipment_item_id?: number | null
  equipment: string
  specimen: string
  specimen_item_ids?: number[]
  params: Record<string, unknown>
  steps: string
  anomalies: string
  dataset_ids?: number[]
}

export interface ExperimentBrief {
  id: number
  code: string
  title: string
  status: RecordStatus
}

// An experiment a run cites: its raw data (dataset_id) is pinned when the run is submitted, and so is each dataset a
// record from before records held their own files linked (datasets, each with its own version).
export interface CitedExperiment extends ExperimentBrief {
  owner: UserBrief
  dataset_id: number | null
  datasets: DatasetBrief[]
  version?: string | null
  changed?: boolean
}

export interface ProcessingRun {
  id: number
  code: string
  project: ProjectBrief | null
  owner: UserBrief
  title: string
  experiments: CitedExperiment[]
  // input datasets cited before runs cited experiments (read-only in the pages)
  inputs: DatasetBrief[]
  script_dataset: DatasetBrief | null
  script_repo: string
  script_commit: string
  script_path: string
  method: string
  method_version: string
  params: Record<string, unknown>
  environment: string
  output_dataset: DatasetBrief | null
  conclusion: string
  status: RecordStatus
  submitted_at: string | null
  created_at: string
  updated_at: string
}

export interface RunWrite {
  project_id?: number | null
  title: string
  experiment_ids: number[]
  // set on create only: a copy keeps the input datasets its source cited before runs cited experiments
  input_ids?: number[]
  // set on create only: a copy shares its source's uploaded scripts
  script_dataset_id?: number
  script_repo: string
  script_commit: string
  script_path: string
  method: string
  method_version: string
  params: Record<string, unknown>
  environment: string
  conclusion: string
}

export type RunBrief = ExperimentBrief

// ---- weekly reports ----

export type ReportStatus = 'draft' | 'submitted' | 'reviewed'

export interface Feedback {
  id: number
  author: UserBrief
  content: string
  created_at: string
}

export interface WeeklyReportBrief {
  id: number
  owner: UserBrief
  week_start: string
  status: ReportStatus
  submitted_at: string | null // the first hand-in: a replaced package keeps it
}

// A student or 其他 of the group, and whether they owe a weekly report. 其他 do not until the advisor says so.
export interface Reporter extends UserBrief {
  role: Role
  identity: Identity | ''
  required: boolean
}

// What the reader still owes: past weeks without a report, the latest first.
export interface Owed {
  required: boolean
  weeks: string[]
  template: string // the file name of the group's form, '' without one
}

// The package (zip, 7z or rar) of a week. The slides are pictures at /api/report-packages/{id}/pages/{n}/, n = 0 for the small picture
// of a result slide: the first slides all look alike.
export interface ReportPackage {
  id: number
  name: string
  size: number
  uploaded_at: string
  kept_until: string // date; the package is deleted then, the slides stay
  available: boolean
  direction: string
  topics: string[] // this week's work as the first slide lists it
  ppt: string // its name while it can be downloaded by itself
  pages: number
  preview: 'waiting' | 'ready' | 'failed' | 'none'
  notes: string[]
  files?: { name: string; size: number }[] // one report only, not in lists
}

export interface WeeklyReport extends WeeklyReportBrief {
  goals: string
  done: string
  findings: string
  next_plan: string
  experiments: ExperimentBrief[]
  datasets: DatasetBrief[]
  runs: RunBrief[]
  feedback: Feedback[]
  package: ReportPackage | null // null: a report written on the page, before packages
  files: ReportFile[]
  created_at: string
  updated_at: string
}

// images and files of the week's work: same shape as a meeting file; url is /api/report-files/{id}/file/
export type ReportFile = MeetingFile

export interface WeeklyReportDigest {
  week_start: string
  reports: WeeklyReport[]
  missing: UserBrief[]
  unread: { week_start: string; count: number }[] // every week with reports the advisor has not been through
}

// ---- history & dashboard ----

export interface HistoryEntry {
  id: number
  date: string
  type: 'created' | 'changed' | 'deleted'
  user: UserBrief | null
  reason: string
  changes: { field: string; old: unknown; new: unknown }[]
}

export interface BorrowedSpecimenReminder {
  loan_id: number
  specimen: SpecimenBrief
  borrowed_at: string
  due_date: string | null
  overdue: boolean
}

export interface Dashboard {
  my: {
    borrowed_specimens: BorrowedSpecimenReminder[]
    borrowed_specimens_count: number
    action_items: MyActionItem[]
    action_items_count?: number
    tasks: WorkbenchTask[]
    tasks_count?: number
    draft_experiments: ExperimentBrief[]
    draft_experiments_count?: number
    draft_runs: RunBrief[]
    draft_runs_count?: number
    // never submitted; a returned one is in returned_purchases
    draft_purchases: Purchase[]
    draft_purchases_count?: number
    // still 待提交 and no invoice uploaded yet
    reimbursements_without_invoice: Reimbursement[]
    reimbursements_without_invoice_count?: number
    current_week_report: WeeklyReportBrief | null
    report_owed: boolean // this week's, not handed in yet
    upcoming_bookings: Booking[]
    upcoming_bookings_count?: number
    unreported_bookings: Booking[]
    unreported_bookings_count?: number
    // my drafts whose last submission was sent back with a comment
    returned_purchases: Purchase[]
    returned_purchases_count?: number
  }
  supervisor: {
    week_start: string
    missing_reports: UserBrief[]
    missing_reports_count?: number
    pending_reviews: WeeklyReportBrief[]
    pending_reviews_count?: number
    // managers: waiting for the initial review; advisors: for the final review
    purchases_to_review: Purchase[]
    purchases_to_review_count?: number
  } | null
  // advisors and managers: open tasks past their due date in the group's projects
  overdue_tasks?: number
  // managers only (they maintain equipment and consumables)
  manager: {
    pending_signups: UserBrief[]
    pending_signups_count?: number
    // approved, not bought yet; bought, not arrived yet
    to_purchase: Purchase[]
    to_purchase_count?: number
    to_receive: Purchase[]
    to_receive_count?: number
    overdue_loans: (BorrowedSpecimenReminder & { borrower: UserBrief })[]
    overdue_loans_count: number
    calibration_due: (EquipmentBrief & { calibration_due: string })[]
    calibration_due_count: number
    equipment_to_check: EquipmentBrief[]
    equipment_to_check_count?: number
    low_stock: Consumable[]
    low_stock_count?: number
    expiring_batches?: { id: number; batch_no: string; expires_on: string; stock: number; consumable__name: string }[]
    expiring_batches_count?: number
  } | null
}

// ---- equipment & bookings ----

// 试样与标准件. defects is null when hidden: a blind test's answer, for students until a manager makes it public.
export type SpecimenKind = 'standard' | 'reference' | 'sample' | 'other'
export type SpecimenStatus = 'available' | 'damaged' | 'retired'
export type DefectKind = 'fbh' | 'sdh' | 'notch' | 'crack' | 'delamination' | 'other'

export interface Defect {
  kind: DefectKind
  size_mm: string | number | null // the server returns "2.00"
  depth_mm: string | number | null
  position: string
  note: string
}

export interface SpecimenLoan {
  id: number
  specimen: { id: number; code: string; name: string }
  borrower: UserBrief
  project: ProjectBrief | null
  purpose: string
  due_date: string | null
  borrowed_at: string
  returned_at: string | null
  returned_by: UserBrief | null
  return_note: string
  return_location: string
  return_photo_url: string | null
}

export interface SpecimenReturnPhoto {
  loan_id: number
  url: string
  location: string
  note: string
  returned_at: string
  returned_by: UserBrief | null
}

export interface LoanWrite {
  project_id?: number | null
  purpose?: string
  due_date?: string | null
}

export interface SpecimenBrief {
  id: number
  code: string
  name: string
  status: SpecimenStatus
}

export interface Specimen extends SpecimenBrief {
  kind: SpecimenKind
  material: string
  dimensions: string
  location: string
  custodian: UserBrief | null
  defects_public: boolean
  defects: (Defect & { id: number })[] | null
  current_loan: SpecimenLoan | null
  latest_return_photo?: SpecimenReturnPhoto | null
  notes: string
  created_at: string
  updated_at: string
}

export interface SpecimenWrite {
  code: string
  name: string
  kind: SpecimenKind
  material: string
  dimensions: string
  location: string
  custodian_id: number | null
  status: SpecimenStatus
  defects_public: boolean
  notes: string
  defects: Defect[]
}

export type EquipmentStatus = 'available' | 'needs_check' | 'repair' | 'retired'

export interface EquipmentBrief {
  id: number
  code: string
  name: string
  status: EquipmentStatus
}

export interface Equipment extends EquipmentBrief {
  model: string
  category: string
  location: string
  custodian: UserBrief | null
  // derived: a booking is running right now ("使用中" is not a stored status)
  in_use: boolean
  purchase_date: string | null
  calibration_due: string | null
  notes: string
  // the arrived purchase request it came from (code only: the request itself is private)
  purchase: PurchaseRef | null
  created_at: string
  updated_at: string
}

// GET /api/equipment/{id}/ only: the latest started use bookings, newest first
export interface EquipmentDetail extends Equipment {
  recent_usage: Booking[]
}

export interface EquipmentWrite {
  code: string
  name: string
  model: string
  category: string
  location: string
  custodian_id: number | null
  status: EquipmentStatus
  purchase_date: string | null
  calibration_due: string | null
  notes: string
  purchase_id: number | null
}

export type BookingKind = 'use' | 'maintenance'
export type Condition = 'normal' | 'abnormal'

export interface UsageReport {
  condition: Condition
  description: string
  photo_url: string | null
  reported_at: string
}

export interface Booking {
  id: number
  equipment: EquipmentBrief
  user: UserBrief
  project: ProjectBrief | null
  kind: BookingKind
  start_at: string
  end_at: string
  purpose: string
  cancelled_at: string | null
  // set when it was ended early: the end it had before (end_at is then the actual end)
  planned_end_at: string | null
  report: UsageReport | null
  created_at: string
}

export interface BookingWrite {
  equipment_id: number
  project_id: number | null
  kind: BookingKind
  start_at: string
  end_at: string
  purpose: string
}

// ---- consumables ----

export interface ConsumableBatch {
  id: number
  batch_no: string
  expires_on: string | null
  stock: number
  can_issue: boolean
}

export interface BatchModeWrite {
  tracks_batches: boolean
  stock_version_seen: number
  opening_batch?: { batch_no: string; expires_on?: string }
}

export interface Consumable {
  id: number
  name: string
  spec: string
  unit: string
  category: string
  location: string
  safety_stock: number
  // sum of all transactions
  stock: number
  // Latest append-only ledger entry id; 0 before the first entry.
  stock_version: number
  low: boolean
  tracks_batches?: boolean
  batches?: ConsumableBatch[]
  nearest_expiry?: string | null
  notes: string
  created_at: string
  updated_at: string
}

export type ConsumableWrite = Pick<Consumable, 'name' | 'spec' | 'unit' | 'category' | 'location' | 'safety_stock' | 'notes'>

export type TxnKind = 'in' | 'out' | 'return' | 'adjust'

export interface StockTxn {
  id: number
  kind: TxnKind | "allocation" | "batch_mode"
  batch?: { batch_no: string; expires_on: string | null } | null
  // signed: out is negative
  quantity: number
  handler: UserBrief
  project: ProjectBrief | null
  purchase: PurchaseRef | null
  note: string
  created_at: string
}

// a line of the group ledger (GET /api/stock-txns/): which consumable it was
export interface LedgerTxn extends StockTxn {
  consumable: { id: number; name: string; spec: string; unit: string }
}

// quantity: positive for in / out / return; the signed difference for adjust
export interface StockTxnWrite {
  // Required for adjust: version shown with the stock used to calculate the difference.
  stock_version_seen?: number
  batch_id?: number
  batch_no?: string
  expires_on?: string
  kind: TxnKind
  quantity: number
  project_id: number | null
  // stock-in only: the arrived purchase request it came from
  purchase_id?: number | null
  note: string
}

// ---- procurement: funds, purchase requests, reimbursements ----
// Amounts are strings with two decimals ("1200.00"), as the API sends them; the server's totals are authoritative.

export interface FundBrief {
  id: number
  code: string
  name: string
  active: boolean
}

export interface Fund extends FundBrief {
  owner: UserBrief | null
  notes: string
  created_at: string
  updated_at: string
}

export interface FundWrite {
  code: string
  name: string
  owner_id: number | null
  active: boolean
  notes: string
}

export type AttachmentKind = 'quote' | 'invoice' | 'other'

export interface Attachment {
  id: number
  kind: AttachmentKind
  name: string
  size: number
  uploaded_by: UserBrief
  // permission-checked download, opens inline
  url: string
  created_at: string
}

export type PurchaseStatus = 'draft' | 'pending_initial' | 'pending_final' | 'approved' | 'purchased' | 'arrived'

export interface PurchaseItem {
  id: number
  name: string
  spec: string
  quantity: number
  unit_price: string
  subtotal: string
  link: string
}

export type PurchaseItemWrite = Pick<PurchaseItem, 'name' | 'spec' | 'quantity' | 'unit_price' | 'link'>

export interface Approval {
  id: number
  stage: 'initial' | 'final'
  reviewer: UserBrief
  verdict: 'approve' | 'return'
  comment: string
  // the total the reviewer saw
  total: string
  created_at: string
}

export interface PurchaseRef {
  id: number
  code: string
}

export interface PurchaseBrief extends PurchaseRef {
  owner: UserBrief
  purpose: string
  status: PurchaseStatus
}

export interface Purchase extends PurchaseBrief {
  fund: FundBrief | null
  items: PurchaseItem[]
  total: string
  // a draft whose last submission was sent back (a withdrawal is not a return)
  returned: boolean
  submitted_at: string | null
  created_at: string
  updated_at: string
}

export interface PurchaseDetail extends Purchase {
  approvals: Approval[]
  attachments: Attachment[]
  linked_equipment: { id: number; code: string; name: string }[]
  linked_stock: { id: number; consumable: string; quantity: number; created_at: string }[]
}

export interface PurchaseWrite {
  fund_id?: number | null
  purpose: string
  // replaces all items
  items: PurchaseItemWrite[]
}

// The submission, status and total on screen; 409 `stale` if any changed since
export interface ReviewWrite {
  verdict: 'approve' | 'return'
  comment: string
  status_seen: PurchaseStatus
  total_seen: string
  submitted_seen: string
}

export type ReimbursementCategory = 'equipment' | 'consumable' | 'travel' | 'ai_tool' | 'other'
export type ReimbursementStatus = 'pending' | 'submitted' | 'paid'

export interface Reimbursement {
  id: number
  code: string
  owner: UserBrief
  fund: FundBrief
  purchase: PurchaseBrief | null
  category: ReimbursementCategory
  amount: string
  occurred_on: string
  description: string
  status: ReimbursementStatus
  submitted_at: string | null
  paid_at: string | null
  attachments: Attachment[]
  created_at: string
  updated_at: string
}

export interface ReimbursementWrite {
  fund_id: number | null
  purchase_id: number | null
  category: ReimbursementCategory
  amount: string
  occurred_on: string
  description: string
}

export type StatsBy = 'fund' | 'category' | 'owner' | 'month'

export interface ReimbursementStats {
  by: StatsBy
  rows: { key: string | number; label: string; count: number; total: string }[]
  count: number
  total: string
}

// ---- system (系统管理, ops account only) ----

export type MailSecurity = 'ssl' | 'starttls' | 'none'

export interface MailSettingsWrite {
  mail_enabled: boolean
  mail_host: string
  mail_port: number
  mail_security: MailSecurity
  mail_username: string
  mail_from: string
  mail_password?: string // write-only; leave out (or blank) to keep the stored one
}

// GET /api/system/version/ — current: APP_VERSION of the running images ("local" for a build from source)
export interface VersionInfo {
  current: string
  latest: string | null // null: nothing released yet, or GitHub unreachable (error)
  url: string
  error: string
  checked_at: string
  update_available: boolean
  agent: boolean // scripts/update-agent.sh runs on the server: 立即更新 instead of the command
}

export interface MailSettings extends Omit<MailSettingsWrite, 'mail_password'> {
  password_set: boolean
  last_mail_error: string
  last_mail_error_at: string | null
}

export interface SystemGroup {
  id: number
  name: string
  finance_email: string
  member_count: number // active members
  created_at: string
}

export type SystemGroupWrite = Pick<SystemGroup, 'name' | 'finance_email'>

export interface Account {
  id: number
  username: string
  name: string
  role: Role
  is_manager: boolean
  is_approver: boolean
  identity: Identity | ''
  enrollment_year: number | null
  member_status: MemberStatus
  tags: string[]
  group: { id: number; name: string } | null
  email: string
  phone: string
  wechat: string
  research_direction: string
  is_active: boolean
  must_change_password: boolean
  pending: boolean
  last_login: string | null
  two_factor_enabled: boolean
  is_staff: boolean
}

export type AccountUpdate = Partial<
  Pick<
    Account,
    | 'username' | 'name' | 'role' | 'is_manager' | 'is_approver' | 'identity' | 'enrollment_year' | 'member_status' | 'tags'
    | 'phone' | 'wechat' | 'research_direction' | 'is_active'
  >
>

export interface AccountCreate
  extends Required<Pick<AccountUpdate, 'username' | 'name' | 'role' | 'phone' | 'wechat' | 'research_direction'>>,
    Pick<AccountUpdate, 'is_manager' | 'is_approver' | 'identity' | 'enrollment_year' | 'tags'> {
  email: string
  group_id: number
  password: string
}

// ---- knowledge base (phase 4) ----

export type DocCategory = 'sdk' | 'manual' | 'experience' | 'procedure' | 'template'

export interface DocVersion {
  id: number
  number: number
  name: string
  size: number
  sha256: string
  note: string
  uploaded_by: UserBrief
  url: string // permission-checked; PDF and images open inline, anything else downloads
  created_at: string
}

export interface Doc {
  id: number
  title: string
  category: DocCategory
  equipment: EquipmentBrief | null
  tags: string[]
  description: string
  author: UserBrief
  latest: DocVersion | null
  created_at: string
  updated_at: string
}

export interface DocDetail extends Doc {
  versions: DocVersion[] // newest first
}

export interface DocWrite {
  title: string
  category: DocCategory
  equipment_id?: number | null
  tags: string[]
  description: string
}

// ---- group meetings (phase 4) ----

export interface AgendaItem {
  id: number
  presenter: UserBrief
  topic: string
}

export interface ActionItem {
  id: number
  owner: UserBrief
  content: string
  due_date: string | null
  done_at: string | null
  // brought into a later meeting (that copy carries on); this one counts as done
  carried_to: { id: number; date: string } | null
}

export interface MyActionItem extends ActionItem {
  meeting: { id: number; date: string; title: string }
}

export interface MeetingFile {
  id: number
  name: string
  size: number
  uploaded_by: UserBrief
  url: string
  created_at: string
}

export interface Meeting {
  id: number
  date: string
  time: string | null // HH:mm
  location: string
  title: string
  recorder: UserBrief | null
  minutes: string
  agenda: AgendaItem[]
  actions: ActionItem[]
  files: MeetingFile[]
  created_by: UserBrief
  created_at: string
  updated_at: string
}

export interface MeetingWrite {
  date: string
  time: string | null
  location: string
  title: string
  // the recorder may change only minutes and actions
  recorder_id: number | null
  minutes: string
  agenda: { presenter_id: number; topic: string }[]
  // an item with id is kept (and keeps its done state); items left out are removed
  // carried_from: a new row copied from an open item of an earlier meeting, which is then marked as carried over
  actions: { id?: number; owner_id: number; content: string; due_date: string | null; carried_from?: number }[]
}

// ---- achievements (phase 4) ----

export type AchievementType = 'paper' | 'patent' | 'award' | 'software'
export type AchievementStatus = 'submitted' | 'accepted' | 'published' | 'filed' | 'granted' | 'awarded' | 'registered'

export interface Achievement {
  id: number
  type: AchievementType
  title: string
  authors: string // as printed, outside authors too
  members: UserBrief[]
  venue: string
  date: string
  status: AchievementStatus
  link: string
  fulltext_name: string
  fulltext_url: string | null
  notes: string
  created_by: UserBrief
  created_at: string
  updated_at: string
}

export interface AchievementWrite {
  type: AchievementType
  title: string
  authors: string
  member_ids: number[]
  venue: string
  date: string
  status: AchievementStatus
  link: string
  notes: string
}

export type TaskStatus = 'todo' | 'doing' | 'done'
export interface WorkbenchTask {
  id: number
  title: string
  due_date: string | null
  status: TaskStatus
  project: { id: number; name: string }
}

export interface ProjectTask extends Omit<WorkbenchTask, 'project'> {
  description: string
  assignee: (UserBrief & { current: boolean }) | null
  milestone: { id: number; title: string } | null
  created_by: number
  history: { actor: string; changes: Record<string, { before: unknown; after: unknown }>; created_at: string }[]
}

export interface TaskWrite {
  title: string
  description: string
  assignee_id: number | null
  milestone_id: number | null
  due_date: string | null
  status: TaskStatus
}
export interface ProjectMilestone {
  id: number
  title: string
  due_date: string | null
  done_at: string | null
  task_total: number
  task_done: number
}
export type MilestoneWrite = Pick<ProjectMilestone, 'title' | 'due_date'> & { done: boolean }

// ---- AI usage ----

export type GatewayModel = { id: string; name: string; efforts: string[] }
export type UsageMetric = 'cost' | 'tokens'
export type UsagePoint = { cost: number; tokens: number; calls: number }
