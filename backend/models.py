"""Django mappings for the existing compliance archive and evidence store."""
from django.db import models
from django.db.models.functions import Now
from uuid import uuid4
from django.conf import settings
from django.utils import timezone


class Edition(models.Model):
    hash = models.TextField(primary_key=True)
    title = models.TextField()
    ids = models.TextField()
    format = models.TextField()
    quality = models.TextField()
    original = models.BinaryField()

    class Meta:
        db_table = "edition"


class Retrieval(models.Model):
    pk = models.CompositePrimaryKey("url", "date")
    url = models.TextField()
    date = models.TextField()
    resolved = models.TextField(null=True)
    filename = models.TextField(null=True)
    hash = models.TextField(null=True)
    issue = models.TextField(null=True)

    class Meta:
        db_table = "retrieval"


class Passage(models.Model):
    id = models.TextField(primary_key=True)
    edition = models.ForeignKey(Edition, db_column="edition", on_delete=models.PROTECT)
    page = models.IntegerField(null=True)
    locator = models.TextField()
    text = models.TextField()
    quality = models.TextField()

    class Meta:
        db_table = "passage"


class Control(models.Model):
    id = models.TextField(primary_key=True)
    title = models.TextField()
    mapping = models.TextField()
    owner_evidence = models.TextField()
    procedure = models.TextField()

    class Meta:
        db_table = "control"


class ProvisionHistory(models.Model):
    pk = models.CompositePrimaryKey("series", "start_date")
    series = models.TextField()
    start_date = models.TextField()
    passage = models.ForeignKey(Passage, on_delete=models.PROTECT)
    date_basis = models.ForeignKey(Passage, db_column="date_basis", related_name="+", on_delete=models.PROTECT)
    recorded_by = models.TextField()
    rationale = models.TextField()

    class Meta:
        db_table = "provision_history"


class Assessment(models.Model):
    id = models.TextField(primary_key=True)
    workspace = models.TextField()
    entity = models.TextField()
    application = models.TextField()
    environment = models.TextField()
    start = models.TextField()
    end = models.TextField()
    control = models.TextField()
    publication = models.ForeignKey("LibraryPublication",null=True,on_delete=models.PROTECT)
    requirement_key = models.CharField(max_length=40,null=True)
    processing_input = models.ForeignKey("DocumentInputVersion",null=True,on_delete=models.PROTECT)
    register_observed_at = models.TextField(null=True)

    class Meta:
        db_table = "assessment"


class LibraryPublication(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class LibraryPublicationEvent(models.Model):
    publication = models.ForeignKey(LibraryPublication,on_delete=models.PROTECT,related_name="events")
    action = models.CharField(max_length=24)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+",null=True)
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["publication","action"],name="unique_publication_action"),
            models.UniqueConstraint(fields=["publication"],condition=models.Q(action__in=["published","returned"]),name="one_publication_review")]


class Evidence(models.Model):
    id = models.TextField(primary_key=True)
    case = models.ForeignKey(Assessment, on_delete=models.PROTECT)
    filename = models.TextField()
    seq = models.IntegerField()
    digest = models.TextField()
    original = models.BinaryField()
    blob = models.ForeignKey("PrivateBlob",null=True,on_delete=models.PROTECT)
    purged_at = models.DateTimeField(null=True)
    status = models.TextField()
    issue = models.TextField(null=True)
    actor = models.TextField()
    created = models.TextField(db_default=Now())

    class Meta:
        db_table = "evidence"
        unique_together = [("case", "filename", "seq")]
        indexes = [models.Index(fields=["case", "filename", "seq"], name="evidence_case")]


class Exhibit(models.Model):
    pk = models.CompositePrimaryKey("version_id", "locator")
    version = models.ForeignKey(Evidence, db_column="version", on_delete=models.PROTECT)
    locator = models.TextField()
    body = models.TextField()

    class Meta:
        db_table = "exhibit"


class WorkspaceRequirement(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey("Workspace",on_delete=models.PROTECT)
    case = models.OneToOneField(Assessment,on_delete=models.PROTECT,related_name="requirement")
    source = models.ForeignKey(Passage,on_delete=models.PROTECT)
    source_snapshot = models.JSONField()
    title = models.CharField(max_length=300)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,related_name="+")
    due_date = models.DateField(null=True)
    revision = models.PositiveIntegerField(default=1)
    review_epoch = models.PositiveIntegerField(default=0)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class RequirementEvidenceLink(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    requirement = models.ForeignKey(WorkspaceRequirement,on_delete=models.PROTECT,related_name="evidence_links")
    evidence = models.ForeignKey(Evidence,on_delete=models.PROTECT)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    revoked_by = models.TextField(null=True)
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["requirement","evidence"],condition=models.Q(revoked_at__isnull=True),name="one_active_requirement_evidence")]


class RequirementReview(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    requirement = models.ForeignKey(WorkspaceRequirement,on_delete=models.PROTECT,related_name="reviews")
    revision = models.PositiveIntegerField()
    outcome = models.CharField(max_length=32)
    reason = models.TextField()
    snapshot = models.JSONField()
    input_sha256 = models.CharField(max_length=64)
    reviewed_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["requirement","revision"],name="requirement_review_revision")]


class RequirementEvent(models.Model):
    requirement = models.ForeignKey(WorkspaceRequirement,on_delete=models.PROTECT,related_name="events")
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=32)
    actor = models.TextField()
    reason = models.TextField()
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["requirement","revision"],name="requirement_event_revision")]


class RequirementLifecycleDecision(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    requirement = models.ForeignKey(WorkspaceRequirement,on_delete=models.PROTECT,related_name="lifecycle_decisions")
    revision = models.PositiveIntegerField()
    from_status = models.CharField(max_length=32)
    status = models.CharField(max_length=32)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    reason = models.TextField()
    run = models.ForeignKey("Run",null=True,on_delete=models.PROTECT)
    evidence_review = models.ForeignKey(RequirementReview,null=True,on_delete=models.PROTECT)
    input_sha256 = models.CharField(max_length=64)
    snapshot = models.JSONField()
    review_due_on = models.DateField(null=True)
    review_basis = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["requirement","revision"],name="requirement_lifecycle_revision")]


class DocumentTemplate(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    key = models.CharField(max_length=80)
    revision = models.PositiveIntegerField()
    kind = models.CharField(max_length=32)
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="authored_document_templates")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["key","revision"],name="document_template_revision")]


class DocumentInput(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey("Workspace",on_delete=models.PROTECT)
    organisation = models.ForeignKey("Organisation",on_delete=models.PROTECT)
    title = models.CharField(max_length=300)
    revision = models.PositiveIntegerField(default=0)
    review_epoch = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="authored_document_inputs")
    created_at = models.DateTimeField(auto_now_add=True)


class DocumentInputVersion(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    record = models.ForeignKey(DocumentInput,on_delete=models.PROTECT,related_name="versions")
    revision = models.PositiveIntegerField()
    profile = models.ForeignKey("CompanyProfile",on_delete=models.PROTECT)
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    support_sha256 = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="authored_document_input_versions")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["record","revision"],name="document_input_revision")]


class WorkspaceDocument(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey("Workspace",on_delete=models.PROTECT)
    organisation = models.ForeignKey("Organisation",on_delete=models.PROTECT)
    kind = models.CharField(max_length=32)
    title = models.CharField(max_length=300)
    revision = models.PositiveIntegerField(default=0)
    review_epoch = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="authored_workspace_documents")
    created_at = models.DateTimeField(auto_now_add=True)


class WorkspaceDocumentVersion(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    document = models.ForeignKey(WorkspaceDocument,on_delete=models.PROTECT,related_name="versions")
    revision = models.PositiveIntegerField()
    template = models.ForeignKey(DocumentTemplate,on_delete=models.PROTECT)
    inputs = models.ForeignKey(DocumentInputVersion,on_delete=models.PROTECT)
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    support_sha256 = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="authored_workspace_document_versions")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["document","revision"],name="workspace_document_revision")]


class DocumentReview(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    template = models.ForeignKey(DocumentTemplate,null=True,on_delete=models.PROTECT,related_name="reviews")
    inputs = models.ForeignKey(DocumentInputVersion,null=True,on_delete=models.PROTECT,related_name="reviews")
    draft = models.ForeignKey(WorkspaceDocumentVersion,null=True,on_delete=models.PROTECT,related_name="reviews")
    outcome = models.CharField(max_length=16)
    reason = models.TextField()
    payload_sha256 = models.CharField(max_length=64)
    support_sha256 = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[
            models.CheckConstraint(condition=(models.Q(template__isnull=False,inputs__isnull=True,draft__isnull=True)|
                models.Q(template__isnull=True,inputs__isnull=False,draft__isnull=True)|
                models.Q(template__isnull=True,inputs__isnull=True,draft__isnull=False)),name="document_review_one_target"),
            models.UniqueConstraint(fields=["template","outcome"],name="document_template_review_outcome"),
            models.UniqueConstraint(fields=["inputs","outcome"],name="document_input_review_outcome"),
            models.UniqueConstraint(fields=["draft","outcome"],name="document_draft_review_outcome"),
            models.UniqueConstraint(fields=["template"],condition=models.Q(outcome__in=["approved","returned"]),name="document_template_one_review"),
            models.UniqueConstraint(fields=["inputs"],condition=models.Q(outcome__in=["approved","returned"]),name="document_inputs_one_review"),
            models.UniqueConstraint(fields=["draft"],condition=models.Q(outcome__in=["approved","returned"]),name="document_draft_one_review"),
        ]


class Confirmation(models.Model):
    pk = models.CompositePrimaryKey("case_id", "rev")
    case = models.ForeignKey(Assessment, on_delete=models.PROTECT)
    rev = models.IntegerField()
    facts = models.TextField()
    versions = models.TextField()
    link_state = models.TextField(null=True)
    actor = models.TextField()
    created = models.TextField(db_default=Now())

    class Meta:
        db_table = "confirmation"


class Run(models.Model):
    id = models.TextField(primary_key=True)
    case = models.ForeignKey(Assessment, on_delete=models.PROTECT)
    fingerprint = models.TextField()
    snapshot = models.TextField()
    actor = models.TextField()
    created = models.TextField(db_default=Now())

    class Meta:
        db_table = "run"
        unique_together = [("case", "fingerprint")]


class Decision(models.Model):
    run = models.OneToOneField(Run, primary_key=True, on_delete=models.PROTECT)
    outcome = models.TextField()
    reason = models.TextField()
    actor = models.TextField()
    created = models.TextField(db_default=Now())

    class Meta:
        db_table = "decision"


class AccessEvent(models.Model):
    workspace = models.TextField()
    actor = models.TextField()
    case_id = models.TextField(null=True)
    resource = models.TextField()
    operation = models.TextField()
    created = models.TextField(db_default=Now())

    class Meta:
        db_table = "access_event"


class Organisation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.TextField(db_index=True)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class CompanyProfile(models.Model):
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="profiles")
    revision = models.PositiveIntegerField()
    legal_name = models.CharField(max_length=300)
    registration_number = models.CharField(max_length=120)
    country = models.CharField(max_length=120)
    registered_address = models.TextField()
    business_activities = models.TextField()
    contact_name = models.CharField(max_length=300)
    contact_email = models.EmailField()
    representative_authority = models.TextField()
    submitted_at = models.DateTimeField(null=True)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation","revision"],name="company_profile_revision")]


class LicenceRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="licences")
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class LicenceVersion(models.Model):
    licence = models.ForeignKey(LicenceRecord, on_delete=models.PROTECT, related_name="versions")
    revision = models.PositiveIntegerField()
    issuer = models.CharField(max_length=300)
    licence_class = models.CharField(max_length=300)
    identifier = models.CharField(max_length=160)
    activities = models.TextField()
    valid_from = models.DateField()
    valid_until = models.DateField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["licence","revision"],name="licence_version_revision")]


class VerificationDecision(models.Model):
    profile = models.OneToOneField(CompanyProfile, null=True, on_delete=models.PROTECT, related_name="verification")
    licence_version = models.OneToOneField(LicenceVersion, null=True, on_delete=models.PROTECT, related_name="verification")
    outcome = models.CharField(max_length=24, choices=[("verified","Verified"),("returned","Returned"),("rejected","Rejected")])
    reason = models.TextField()
    sources = models.JSONField(default=list)
    reviewer = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(
            models.Q(profile__isnull=False,licence_version__isnull=True) |
            models.Q(profile__isnull=True,licence_version__isnull=False)),name="verification_exactly_one_target")]


class AccountProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    email_verified = models.BooleanField(default=False)
    account_type = models.CharField(max_length=24,default="organisation",choices=[("organisation","Organisation"),("external_dpco","External DPCO")])


class Workspace(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    name = models.CharField(max_length=200)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    state = models.CharField(max_length=16,default="active")
    lifecycle_revision = models.PositiveIntegerField(default=1)
    closing_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)


WORKSPACE_ROLES = [(r,r.title()) for r in ("owner","admin","reviewer","contributor","viewer")]


class Membership(models.Model):
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT,related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    role = models.CharField(max_length=20,choices=WORKSPACE_ROLES)
    active = models.BooleanField(default=True)
    can_review_applicability = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","user"],name="unique_workspace_member")]


class AccountAction(models.Model):
    digest = models.CharField(max_length=64,primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    purpose = models.CharField(max_length=20)
    auth_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)


class WorkspaceInvitation(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    email = models.EmailField()
    role = models.CharField(max_length=20,choices=WORKSPACE_ROLES)
    digest = models.CharField(max_length=64,unique=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)


class AuthThrottle(models.Model):
    key = models.CharField(max_length=64,primary_key=True)
    attempts = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField()


class AccountSession(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    session_key = models.CharField(max_length=40,unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CompliancePlan(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    organisation = models.ForeignKey(Organisation,on_delete=models.PROTECT)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class PlanRevision(models.Model):
    plan = models.ForeignKey(CompliancePlan,on_delete=models.PROTECT,related_name="revisions")
    revision = models.PositiveIntegerField()
    name = models.CharField(max_length=200)
    activity = models.TextField()
    application = models.CharField(max_length=300)
    environment = models.CharField(max_length=300)
    start = models.DateField()
    end = models.DateField()
    company_snapshot = models.JSONField()
    licence_snapshots = models.JSONField(default=list)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["plan","revision"],name="plan_revision")]


class PlannedControl(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    plan = models.ForeignKey(CompliancePlan,on_delete=models.PROTECT,related_name="items")
    control = models.ForeignKey(Control,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["plan","control"],name="unique_plan_control")]


class PlannedControlRevision(models.Model):
    item = models.ForeignKey(PlannedControl,on_delete=models.PROTECT,related_name="revisions")
    revision = models.PositiveIntegerField()
    control_snapshot = models.JSONField()
    source_snapshots = models.JSONField(default=list)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT)
    cadence = models.CharField(max_length=30)
    cadence_basis = models.TextField()
    due_date = models.DateField(null=True)
    evidence_requests = models.JSONField(default=list)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item","revision"],name="planned_control_revision")]


class ApplicabilityDecision(models.Model):
    plan_revision = models.ForeignKey(PlanRevision,on_delete=models.PROTECT)
    item_revision = models.ForeignKey(PlannedControlRevision,on_delete=models.PROTECT)
    outcome = models.CharField(max_length=24,choices=[("applies","Applies"),("excluded","Excluded"),("unresolved","Unresolved")])
    rationale = models.TextField()
    reviewer_qualification = models.TextField()
    reviewed_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["plan_revision","item_revision"],name="applicability_review_revision")]


class RemediationTask(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    source_run = models.ForeignKey(Run,on_delete=models.PROTECT,related_name="remediation_tasks")
    gap_key = models.CharField(max_length=64)
    gap_snapshot = models.JSONField()
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    due_date = models.DateField()
    status = models.CharField(max_length=24,default="open")
    revision = models.PositiveIntegerField(default=1)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source_run","gap_key"],name="unique_run_remediation_gap")]


class FixSubmission(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    task = models.ForeignKey(RemediationTask,on_delete=models.PROTECT,related_name="submissions")
    case = models.ForeignKey(Assessment,on_delete=models.PROTECT)
    note = models.TextField()
    evidence_versions = models.JSONField()
    submitted_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class RemediationRetest(models.Model):
    submission = models.OneToOneField(FixSubmission,on_delete=models.PROTECT,related_name="retest")
    run = models.ForeignKey(Run,on_delete=models.PROTECT)
    resolved = models.BooleanField()
    explanation = models.TextField()
    performed_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class FixReview(models.Model):
    submission = models.OneToOneField(FixSubmission,on_delete=models.PROTECT,related_name="review")
    outcome = models.CharField(max_length=24)
    reason = models.TextField()
    reviewed_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class RemediationEvent(models.Model):
    task = models.ForeignKey(RemediationTask,on_delete=models.PROTECT,related_name="events")
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=40)
    actor = models.TextField()
    note = models.TextField()
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task","revision"],name="remediation_event_revision")]


class NotificationPreference(models.Model):
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    email_enabled = models.BooleanField(default=False)
    deadline_reminders = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","user"],name="notification_preference_member")]


class Notification(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    task = models.ForeignKey(RemediationTask,null=True,on_delete=models.PROTECT,related_name="notifications")
    operational_record = models.ForeignKey("OperationalRecord",null=True,on_delete=models.PROTECT,related_name="notifications")
    auditor_engagement = models.ForeignKey("AuditorEngagement",null=True,on_delete=models.PROTECT,related_name="notifications")
    provider_run = models.ForeignKey("ProviderCollectionRun",null=True,on_delete=models.PROTECT,related_name="notifications")
    event = models.ForeignKey(RemediationEvent,null=True,on_delete=models.PROTECT)
    kind = models.CharField(max_length=40)
    dedupe_key = models.CharField(max_length=64)
    title = models.CharField(max_length=200)
    data = models.JSONField(default=dict)
    read_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","recipient","dedupe_key"],name="notification_recipient_key"),
            models.CheckConstraint(condition=(models.Q(task__isnull=False,operational_record__isnull=True,auditor_engagement__isnull=True,provider_run__isnull=True)|
                models.Q(task__isnull=True,operational_record__isnull=False,auditor_engagement__isnull=True,provider_run__isnull=True)|
                models.Q(task__isnull=True,operational_record__isnull=True,auditor_engagement__isnull=False,provider_run__isnull=True)|
                models.Q(task__isnull=True,operational_record__isnull=True,auditor_engagement__isnull=True,provider_run__isnull=False)),name="notification_one_target")]
        indexes = [models.Index(fields=["workspace","recipient","read_at","created_at"],name="notification_inbox")]


class NotificationEmail(models.Model):
    notification = models.OneToOneField(Notification,on_delete=models.PROTECT,related_name="email_delivery")
    status = models.CharField(max_length=16,default="pending")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    last_error = models.CharField(max_length=200,blank=True)
    sent_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)


class ComplianceReport(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    supersedes = models.ForeignKey("self",null=True,on_delete=models.PROTECT)
    request_key = models.CharField(max_length=100,null=True)
    request_hash = models.CharField(max_length=64)
    snapshot = models.JSONField()
    snapshot_sha256 = models.CharField(max_length=64)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","request_key"],name="report_request_key")]


class ReportDecision(models.Model):
    report = models.OneToOneField(ComplianceReport,on_delete=models.PROTECT,related_name="decision")
    outcome = models.CharField(max_length=16)
    reason = models.TextField()
    snapshot_sha256 = models.CharField(max_length=64)
    acknowledged_limitations = models.BooleanField(default=False)
    reviewed_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class ReportWithdrawal(models.Model):
    report = models.OneToOneField(ComplianceReport,on_delete=models.PROTECT)
    reason = models.TextField()
    withdrawn_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class AuditPack(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    report = models.OneToOneField(ComplianceReport,on_delete=models.PROTECT,related_name="audit_pack")
    manifest = models.JSONField()
    archive = models.BinaryField()
    blob = models.ForeignKey("PrivateBlob",null=True,on_delete=models.PROTECT)
    purged_at = models.DateTimeField(null=True)
    content_status = models.CharField(max_length=16,default="available")
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class ReportDownloadGrant(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    report = models.ForeignKey(ComplianceReport,on_delete=models.PROTECT,related_name="download_grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)
    reason = models.TextField()
    granted_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class BackgroundJob(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    request_id = models.UUIDField(null=True)
    security_revision = models.PositiveIntegerField(null=True)
    access_grant = models.ForeignKey("AccessGrant",null=True,on_delete=models.PROTECT)
    access_grant_revision = models.PositiveIntegerField(null=True)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="requested_jobs")
    execution_user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="execution_jobs")
    kind = models.CharField(max_length=24)
    fingerprint = models.CharField(max_length=64)
    payload = models.JSONField()
    evidence = models.OneToOneField(Evidence,null=True,on_delete=models.PROTECT,related_name="processing_job")
    status = models.CharField(max_length=16,default="queued")
    attempts = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveIntegerField(default=3)
    retryable = models.BooleanField(default=True)
    available_at = models.DateTimeField(default=timezone.now)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    result = models.JSONField(default=dict)
    error_code = models.CharField(max_length=40,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","kind","fingerprint"],name="job_input_fingerprint")]
        indexes = [models.Index(fields=["status","available_at"],name="job_available"),
                   models.Index(fields=["workspace","status","created_at"],name="workspace_jobs")]


class JobAttempt(models.Model):
    job = models.ForeignKey(BackgroundJob,on_delete=models.PROTECT,related_name="attempt_history")
    number = models.PositiveIntegerField()
    lease_token = models.UUIDField(unique=True)
    worker_id = models.CharField(max_length=100)
    execution_user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    outcome = models.CharField(max_length=16,default="running")
    error_code = models.CharField(max_length=40,blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["job","number"],name="job_attempt_number")]


class JobRequest(models.Model):
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    job = models.ForeignKey(BackgroundJob,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","key"],name="job_idempotency_key")]


class PrivateBlob(models.Model):
    storage_backend = models.CharField(max_length=64, default="local", editable=False)
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.TextField()
    object_key = models.CharField(max_length=120,unique=True)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    purpose = models.CharField(max_length=20)
    state = models.CharField(max_length=20,default="available")
    scan_revision = models.PositiveIntegerField(default=1)
    scanned_at = models.DateTimeField(null=True)
    scan_token = models.UUIDField(null=True)
    scan_started_at = models.DateTimeField(null=True)
    scanner = models.CharField(max_length=100,blank=True)
    purged_at = models.DateTimeField(null=True)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class BlobScan(models.Model):
    blob = models.ForeignKey(PrivateBlob,on_delete=models.PROTECT,related_name="scans")
    revision = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    outcome = models.CharField(max_length=20)
    scanner = models.CharField(max_length=100)
    actor = models.TextField()
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class RetentionPolicyRevision(models.Model):
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    revision = models.PositiveIntegerField()
    enabled = models.BooleanField(default=False)
    evidence_days = models.PositiveIntegerField(null=True)
    export_days = models.PositiveIntegerField(null=True)
    rationale = models.TextField()
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","revision"],name="retention_policy_revision")]


class LegalHold(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    scope = models.CharField(max_length=16)
    target_id = models.CharField(max_length=100)
    preserved_evidence_ids = models.JSONField(default=list)
    reason = models.TextField()
    reference = models.CharField(max_length=200,blank=True)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class HoldRelease(models.Model):
    hold = models.OneToOneField(LegalHold,on_delete=models.PROTECT)
    reason = models.TextField()
    released_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class DeletionPreview(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    selection = models.JSONField()
    snapshot = models.JSONField()
    snapshot_sha256 = models.CharField(max_length=64)
    reason = models.TextField()
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()


class PurgeExecution(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    preview = models.OneToOneField(DeletionPreview,on_delete=models.PROTECT)
    job = models.OneToOneField(BackgroundJob,on_delete=models.PROTECT)
    started_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)


class PurgeItem(models.Model):
    execution = models.ForeignKey(PurgeExecution,on_delete=models.PROTECT,related_name="items")
    kind = models.CharField(max_length=16)
    target_id = models.CharField(max_length=100)
    blob = models.ForeignKey(PrivateBlob,null=True,on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16,default="marked")
    file_was_present = models.BooleanField(null=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["execution","kind","target_id"],name="purge_item_target")]


class WorkspaceLifecycleEvent(models.Model):
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT,related_name="lifecycle_events")
    revision = models.PositiveIntegerField()
    previous_state = models.CharField(max_length=16)
    state = models.CharField(max_length=16)
    reason = models.TextField()
    actor = models.TextField()
    effects = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","revision"],name="workspace_lifecycle_revision")]


class WorkspaceExport(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    job = models.OneToOneField(BackgroundJob,on_delete=models.PROTECT)
    lifecycle_revision = models.PositiveIntegerField()
    source_fingerprint = models.CharField(max_length=64)
    allow_omissions = models.BooleanField(default=False)
    inventory = models.JSONField(default=dict)
    manifest = models.JSONField(default=dict)
    blob = models.ForeignKey(PrivateBlob,null=True,on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64,blank=True)
    size = models.PositiveIntegerField(default=0)
    content_status = models.CharField(max_length=16,default="not_generated")
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    ready_at = models.DateTimeField(null=True)
    purged_at = models.DateTimeField(null=True)


class RecoveryAnchor(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    journal_id = models.UUIDField(default=uuid4)
    sequence = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)


class RecoveryBackup(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    status = models.CharField(max_length=16, default="running")
    reason = models.TextField()
    actor = models.TextField()
    manifest_sha256 = models.CharField(max_length=64, blank=True)
    database_sha256 = models.CharField(max_length=64, blank=True)
    object_count = models.PositiveIntegerField(default=0)
    total_bytes = models.PositiveBigIntegerField(default=0)
    error_code = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)


class RecoveryCheck(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    backup = models.ForeignKey(RecoveryBackup, on_delete=models.PROTECT)
    mode = models.CharField(max_length=16)
    status = models.CharField(max_length=16, default="running")
    reason = models.TextField()
    actor = models.TextField()
    report = models.JSONField(default=dict)
    error_code = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)


class OperationalControl(models.Model):
    scope = models.CharField(max_length=40,default="global")
    service = models.CharField(max_length=24)
    revision = models.PositiveIntegerField(default=0)
    paused = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope","service"],name="operational_control_scope")]


class OperationalControlEvent(models.Model):
    scope = models.CharField(max_length=40)
    service = models.CharField(max_length=24)
    revision = models.PositiveIntegerField()
    paused = models.BooleanField()
    actor = models.TextField()
    reason = models.TextField()
    request_id = models.UUIDField(null=True)
    effects = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope","service","revision"],name="operational_control_event_revision")]


class WorkerHeartbeat(models.Model):
    worker_id = models.CharField(max_length=100,primary_key=True)
    workspace = models.ForeignKey(Workspace,null=True,on_delete=models.PROTECT)
    mode = models.CharField(max_length=12)
    state = models.CharField(max_length=12,default="idle")
    current_job = models.ForeignKey(BackgroundJob,null=True,on_delete=models.PROTECT)
    started_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(default=timezone.now)
    stopped_at = models.DateTimeField(null=True)


class OperationalAlert(models.Model):
    key = models.CharField(max_length=160,unique=True)
    code = models.CharField(max_length=60)
    scope = models.CharField(max_length=40,default="global")
    severity = models.CharField(max_length=12)
    status = models.CharField(max_length=16,default="open")
    details = models.JSONField(default=dict)
    episode = models.PositiveIntegerField(default=1)
    first_seen = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True)


class OperationalAlertEvent(models.Model):
    alert = models.ForeignKey(OperationalAlert,on_delete=models.PROTECT,related_name="history")
    action = models.CharField(max_length=20)
    actor = models.TextField()
    reason = models.TextField(blank=True)
    episode = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class RequestFailure(models.Model):
    request_id = models.UUIDField(db_index=True)
    method = models.CharField(max_length=12)
    route = models.CharField(max_length=240)
    status_code = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now,db_index=True)


class MFADevice(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,primary_key=True)
    encrypted_secret = models.TextField(blank=True)
    enabled = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=0)
    last_counter = models.BigIntegerField(default=-1)
    pending_secret = models.TextField(blank=True)
    pending_until = models.DateTimeField(null=True)
    enabled_at = models.DateTimeField(null=True)


class MFARecoveryCode(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    revision = models.PositiveIntegerField()
    digest = models.CharField(max_length=64,unique=True)
    used_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class SecurityRateBucket(models.Model):
    key = models.CharField(max_length=64,primary_key=True)
    attempts = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(default=timezone.now)


class SecurityAuditEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name="security_actions")
    subject = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name="security_history")
    workspace_id = models.UUIDField(null=True)
    event = models.CharField(max_length=64)
    outcome = models.CharField(max_length=16)
    request_id = models.UUIDField(null=True)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now,db_index=True)


class AccessGrant(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    grantee = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="access_grants")
    kind = models.CharField(max_length=12)
    status = models.CharField(max_length=16)
    revision = models.PositiveIntegerField(default=1)
    permissions = models.JSONField(default=list)
    scope = models.JSONField(default=dict)
    starts_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    reason = models.TextField()
    reference = models.CharField(max_length=200,blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="created_access_grants")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name="approved_access_grants")
    accepted_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AccessGrantEvent(models.Model):
    grant = models.ForeignKey(AccessGrant,on_delete=models.PROTECT,related_name="history")
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=24)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT)
    reason = models.TextField()
    request_id = models.UUIDField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["grant","revision"],name="access_grant_event_revision")]


class DelegatedAccessEvent(models.Model):
    grant = models.ForeignKey(AccessGrant,on_delete=models.PROTECT,related_name="access_history")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    request_id = models.UUIDField(null=True)
    route = models.CharField(max_length=240)
    method = models.CharField(max_length=12)
    permission = models.CharField(max_length=120)
    assessment_id = models.CharField(max_length=100,blank=True)
    resource_type = models.CharField(max_length=32,blank=True)
    resource_id = models.CharField(max_length=100,blank=True)
    status_code = models.PositiveIntegerField()
    job = models.ForeignKey(BackgroundJob,null=True,on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now,db_index=True)


class AnalystRun(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    case = models.ForeignKey(Assessment,on_delete=models.PROTECT)
    source_run = models.ForeignKey(Run,null=True,on_delete=models.PROTECT)
    job = models.OneToOneField(BackgroundJob,null=True,on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    support_sha256 = models.CharField(max_length=64)
    question_sha256 = models.CharField(max_length=64)
    mode = models.CharField(max_length=16)
    model = models.CharField(max_length=120)
    model_digest = models.CharField(max_length=80)
    prompt_version = models.CharField(max_length=40)
    retriever_version = models.CharField(max_length=40)
    manifest = models.JSONField(default=dict)
    review_epoch = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["workspace","fingerprint"],name="analyst_request_fingerprint")]


class AnalystArtifact(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    run = models.ForeignKey(AnalystRun,on_delete=models.PROTECT,related_name="artifacts")
    kind = models.CharField(max_length=12)
    blob = models.OneToOneField(PrivateBlob,on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    content_status = models.CharField(max_length=16,default="available")
    created_at = models.DateTimeField(auto_now_add=True)
    purged_at = models.DateTimeField(null=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["run","kind"],name="analyst_artifact_kind")]


class AnalystReview(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    run = models.ForeignKey(AnalystRun,on_delete=models.PROTECT,related_name="reviews")
    outcome = models.CharField(max_length=16)
    reason = models.TextField()
    claim_decisions = models.JSONField(default=list)
    output_sha256 = models.CharField(max_length=64)
    support_sha256 = models.CharField(max_length=64)
    review_epoch = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["run","review_epoch","outcome"],name="analyst_review_outcome"),
            models.UniqueConstraint(fields=["run","review_epoch"],condition=models.Q(outcome__in=["approved","returned"]),name="analyst_one_review")]


class AnalystLease(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True,default=1)
    token = models.UUIDField(null=True)
    expires_at = models.DateTimeField(null=True)


class CollectorBundle(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    case = models.ForeignKey(Assessment,on_delete=models.PROTECT)
    external_id = models.UUIDField()
    archive = models.OneToOneField(Evidence,on_delete=models.PROTECT,related_name="collector_bundle")
    job = models.OneToOneField(BackgroundJob,null=True,on_delete=models.PROTECT)
    protocol = models.CharField(max_length=32,default="evidence-bundle/1")
    manifest_sha256 = models.CharField(max_length=64)
    preview_sha256 = models.CharField(max_length=64)
    scope_sha256 = models.CharField(max_length=64)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    approved_at = models.DateTimeField(auto_now_add=True)
    validated_at = models.DateTimeField(null=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["workspace","external_id"],name="collector_external_bundle_id")]


class CollectorMember(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    bundle = models.ForeignKey(CollectorBundle,on_delete=models.PROTECT,related_name="members")
    file_id = models.CharField(max_length=40)
    path = models.CharField(max_length=80)
    evidence_kind = models.CharField(max_length=40)
    captured_at = models.DateTimeField()
    evidence = models.OneToOneField(Evidence,on_delete=models.PROTECT,related_name="collector_member")

    class Meta:
        constraints=[models.UniqueConstraint(fields=["bundle","file_id"],name="collector_bundle_member")]


class OperationalRecord(models.Model):
    """Customer work, distinct from a control's legal/evidence decision."""
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    kind = models.CharField(max_length=24)
    reference = models.CharField(max_length=100)
    revision = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=24,default="open")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="operational_work")
    due_date = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="operational_records_created")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["workspace","kind","reference"],name="operational_external_reference")]


class OperationalRecordVersion(models.Model):
    record = models.ForeignKey(OperationalRecord,on_delete=models.PROTECT,related_name="versions")
    revision = models.PositiveIntegerField()
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["record","revision"],name="operational_version")]


class OperationalRecordEvent(models.Model):
    record = models.ForeignKey(OperationalRecord,on_delete=models.PROTECT,related_name="events")
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=24)
    reason = models.CharField(max_length=2000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class EvidenceCatalogueEntry(models.Model):
    evidence = models.OneToOneField(Evidence,on_delete=models.PROTECT,related_name="catalogue_entry")
    category = models.CharField(max_length=80)
    label = models.CharField(max_length=200)
    period_start = models.DateField()
    period_end = models.DateField()
    tags = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)


class RegulatoryWatch(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    url = models.URLField(max_length=1500)
    title = models.CharField(max_length=200)
    control_ids = models.JSONField(default=list)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="regulatory_watches")
    checked_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=40,blank=True)
    last_sha256 = models.CharField(max_length=64,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["workspace","url"],name="regulatory_watch_url")]


class EvidenceCatalogueRevision(models.Model):
    entry = models.ForeignKey(EvidenceCatalogueEntry,on_delete=models.PROTECT,related_name="history")
    revision = models.PositiveIntegerField()
    payload = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["entry","revision"],name="evidence_classification_revision")]


class RegulatoryObservation(models.Model):
    watch = models.ForeignKey(RegulatoryWatch,on_delete=models.PROTECT,related_name="observations")
    previous_sha256 = models.CharField(max_length=64,blank=True)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    change_record = models.OneToOneField(OperationalRecord,null=True,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class SigningKey(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    public_key = models.CharField(max_length=44)
    fingerprint = models.CharField(max_length=64,unique=True)
    label = models.CharField(max_length=100)
    mfa_revision = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True)
    revocation_reason = models.CharField(max_length=2000,blank=True)


class SigningChallenge(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    purpose = models.CharField(max_length=16)
    key = models.ForeignKey(SigningKey,null=True,on_delete=models.PROTECT)
    report = models.ForeignKey(ComplianceReport,null=True,on_delete=models.PROTECT)
    handoff = models.ForeignKey("DPCOHandoff",null=True,on_delete=models.PROTECT)
    payload = models.JSONField()
    payload_sha256 = models.CharField(max_length=64)
    session_binding = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AuditSignature(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    report = models.ForeignKey(ComplianceReport,on_delete=models.PROTECT,related_name="signatures")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    key = models.ForeignKey(SigningKey,on_delete=models.PROTECT)
    challenge = models.OneToOneField(SigningChallenge,on_delete=models.PROTECT)
    kind = models.CharField(max_length=16)
    parent = models.ForeignKey("self",null=True,on_delete=models.PROTECT)
    handoff = models.OneToOneField("DPCOHandoff",null=True,on_delete=models.PROTECT,related_name="countersignature")
    payload = models.JSONField()
    signature = models.CharField(max_length=88)
    public_key = models.CharField(max_length=44)
    sha256 = models.CharField(max_length=64,unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["report"],condition=models.Q(kind="internal"),name="one_internal_audit_signature")]


class AuditSignatureRevocation(models.Model):
    signature = models.OneToOneField(AuditSignature,on_delete=models.PROTECT,related_name="revocation")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT)
    reason = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)


class DPCOHandoff(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    report = models.ForeignKey(ComplianceReport,on_delete=models.PROTECT,related_name="dpco_handoffs")
    internal_signature = models.ForeignKey(AuditSignature,on_delete=models.PROTECT)
    grant = models.OneToOneField("AccessGrant",on_delete=models.PROTECT,related_name="signing_handoff")
    identity = models.JSONField()
    downloaded_sha256 = models.CharField(max_length=64,blank=True)
    downloaded_at = models.DateTimeField(null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class SigningInvitationEmail(models.Model):
    handoff = models.OneToOneField(DPCOHandoff,on_delete=models.PROTECT)
    status = models.CharField(max_length=16,default="pending")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=40,blank=True)


class AuditCycle(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    name = models.CharField(max_length=200)
    start = models.DateField()
    end = models.DateField()
    state = models.CharField(max_length=16, default="active", choices=[("active", "Active"), ("closed", "Closed")])
    revision = models.PositiveIntegerField(default=1)
    created_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(end__gte=models.F("start")), name="audit_cycle_dates"),
            models.UniqueConstraint(fields=["workspace", "name"], name="audit_cycle_workspace_name")]


class AuditCycleLink(models.Model):
    """An explicit association; snapshots never replace the underlying review decisions."""
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    cycle = models.ForeignKey(AuditCycle, on_delete=models.PROTECT, related_name="links")
    plan = models.ForeignKey(CompliancePlan, null=True, on_delete=models.PROTECT)
    assessment = models.ForeignKey(Assessment, null=True, on_delete=models.PROTECT)
    evidence = models.ForeignKey(Evidence, null=True, on_delete=models.PROTECT)
    report = models.ForeignKey(ComplianceReport, null=True, on_delete=models.PROTECT)
    snapshot = models.JSONField()
    reason = models.CharField(max_length=2000)
    linked_by = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True)
    revoked_by = models.TextField(blank=True)
    revocation_reason = models.CharField(max_length=2000, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(
            models.Q(plan__isnull=False, assessment__isnull=True, evidence__isnull=True, report__isnull=True) |
            models.Q(plan__isnull=True, assessment__isnull=False, evidence__isnull=True, report__isnull=True) |
            models.Q(plan__isnull=True, assessment__isnull=True, evidence__isnull=False, report__isnull=True) |
            models.Q(plan__isnull=True, assessment__isnull=True, evidence__isnull=True, report__isnull=False)
        ), name="audit_cycle_one_target")] + [models.UniqueConstraint(fields=["cycle", kind],
            condition=models.Q(**{kind+"__isnull": False, "revoked_at__isnull": True}),
            name="audit_cycle_active_"+kind) for kind in ("plan", "assessment", "evidence", "report")]


class AuditCycleEvent(models.Model):
    cycle = models.ForeignKey(AuditCycle, on_delete=models.PROTECT, related_name="events")
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=24)
    actor = models.TextField()
    reason = models.CharField(max_length=2000)
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["cycle", "revision"], name="audit_cycle_event_revision")]


class EvidenceIntake(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    request_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace", "request_key"], name="evidence_intake_request_key")]


class EvidenceIntakeItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    intake = models.ForeignKey(EvidenceIntake, on_delete=models.PROTECT, related_name="items")
    client_ref = models.CharField(max_length=60)
    assessment = models.ForeignKey(Assessment, on_delete=models.PROTECT)
    filename = models.CharField(max_length=200)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    control_id = models.CharField(max_length=20)
    period_start = models.DateField()
    period_end = models.DateField()
    scope_snapshot = models.JSONField()
    state = models.CharField(max_length=20, default="waiting_upload")
    evidence = models.ForeignKey(Evidence, null=True, on_delete=models.PROTECT)
    job = models.ForeignKey(BackgroundJob, null=True, on_delete=models.PROTECT)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    revision = models.PositiveIntegerField(default=1)
    receipt = models.JSONField(default=dict)
    observations = models.JSONField(default=list)
    observation_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["intake", "client_ref"], name="intake_item_client_ref"),
            models.CheckConstraint(condition=models.Q(period_end__gte=models.F("period_start")), name="intake_item_period")]


class EvidenceIntakeEvent(models.Model):
    intake = models.ForeignKey(EvidenceIntake, on_delete=models.PROTECT, related_name="events")
    item = models.ForeignKey(EvidenceIntakeItem, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=30)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class EvidenceIntakeReview(models.Model):
    item = models.ForeignKey(EvidenceIntakeItem, on_delete=models.PROTECT, related_name="reviews")
    revision = models.PositiveIntegerField()
    evidence = models.ForeignKey(Evidence, on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    observation_hash = models.CharField(max_length=64)
    outcome = models.CharField(max_length=24)
    reason = models.CharField(max_length=2000)
    display_name = models.CharField(max_length=200, blank=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "revision"], name="intake_review_revision")]


class EvidenceExtraction(models.Model):
    evidence = models.OneToOneField(Evidence, on_delete=models.PROTECT, related_name="extraction")
    sha256 = models.CharField(max_length=64)
    metadata = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class CyclePreparation(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid4,editable=False)
    workspace = models.ForeignKey(Workspace,on_delete=models.PROTECT)
    cycle = models.ForeignKey(AuditCycle,on_delete=models.PROTECT,related_name='preparations')
    source_cycle = models.ForeignKey(AuditCycle,null=True,on_delete=models.PROTECT,related_name='carry_forward_proposals')
    kind = models.CharField(max_length=24)
    revision = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20,default='proposed')
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    request_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name='+')
    result = models.JSONField(default=dict)
    result_sha256 = models.CharField(max_length=64,blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=['workspace','request_key'],name='cycle_preparation_request')]


class CyclePreparationEvent(models.Model):
    preparation = models.ForeignKey(CyclePreparation,on_delete=models.PROTECT,related_name='events')
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=24)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT)
    reason = models.CharField(max_length=2000)
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=['preparation','revision'],name='cycle_preparation_revision')]


class ContentRiskObservation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    evidence = models.ForeignKey(Evidence, null=True, on_delete=models.PROTECT)
    deliverable = models.ForeignKey('AuditorDeliverable', null=True, on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    rules_version = models.CharField(max_length=40)
    fingerprint = models.CharField(max_length=64)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(evidence__isnull=False,deliverable__isnull=True)|models.Q(evidence__isnull=True,deliverable__isnull=False)),name='content_risk_one_source')]


class ContentRiskDecision(models.Model):
    observation = models.ForeignKey(ContentRiskObservation, on_delete=models.PROTECT, related_name='decisions')
    revision = models.PositiveIntegerField()
    outcome = models.CharField(max_length=24)
    reason = models.CharField(max_length=2000)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['observation','revision'],name='content_risk_decision_revision')]


class RedactedDerivative(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    source = models.ForeignKey(ContentRiskObservation, on_delete=models.PROTECT)
    evidence = models.OneToOneField(Evidence, on_delete=models.PROTECT)
    ranges = models.JSONField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    approval_reason = models.CharField(max_length=2000, blank=True)
    approved_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class DPCOEmailInvitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    report = models.ForeignKey(ComplianceReport, on_delete=models.PROTECT)
    internal_signature = models.ForeignKey('AuditSignature', on_delete=models.PROTECT)
    email = models.EmailField()
    identity = models.JSONField()
    capabilities = models.JSONField()
    reason = models.CharField(max_length=2000)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=16, default='offered')
    revision = models.PositiveIntegerField(default=1)
    request_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    handoff = models.OneToOneField('DPCOHandoff', null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['report','request_key'],name='dpco_email_invitation_request')]


class DPCOEmailDelivery(models.Model):
    invitation = models.ForeignKey(DPCOEmailInvitation, on_delete=models.PROTECT, related_name='deliveries')
    generation = models.PositiveIntegerField()
    status = models.CharField(max_length=16, default='pending')
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=50, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['invitation','generation'],name='dpco_email_delivery_generation')]


class DPCOEmailInvitationEvent(models.Model):
    invitation = models.ForeignKey(DPCOEmailInvitation, on_delete=models.PROTECT, related_name='events')
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=24)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    reason = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['invitation','revision'],name='dpco_email_invitation_revision')]


class AuditorEngagement(models.Model):
    handoff = models.OneToOneField(DPCOHandoff, primary_key=True, on_delete=models.PROTECT, related_name="audit_review")
    require_review = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=24, default="in_review")
    completion = models.JSONField(default=dict)
    completion_sha256 = models.CharField(max_length=64, blank=True)


class AuditorArtifact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    engagement = models.ForeignKey(AuditorEngagement, on_delete=models.PROTECT, related_name="artifacts")
    key = models.CharField(max_length=64)
    snapshot = models.JSONField()
    status = models.CharField(max_length=32, default="pending")
    latest_submission = models.ForeignKey("AuditorResubmission", null=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["engagement", "key"], name="auditor_artifact_identity")]


class AuditorResubmission(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    artifact = models.ForeignKey(AuditorArtifact, on_delete=models.PROTECT, related_name="submissions")
    evidence = models.ForeignKey(Evidence, on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    note = models.CharField(max_length=2000)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class AuditorEvent(models.Model):
    engagement = models.ForeignKey(AuditorEngagement, on_delete=models.PROTECT, related_name="events")
    revision = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=32)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["engagement", "revision"], name="auditor_event_revision")]


class AuditorDeliverable(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    engagement = models.ForeignKey(AuditorEngagement, on_delete=models.PROTECT, related_name="deliverables")
    kind = models.CharField(max_length=32)
    version = models.PositiveIntegerField()
    filename = models.CharField(max_length=200, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    size = models.PositiveIntegerField(default=0)
    metadata = models.JSONField()
    processing = models.JSONField(default=dict)
    request_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    blob = models.ForeignKey(PrivateBlob, null=True, on_delete=models.PROTECT)
    job = models.ForeignKey(BackgroundJob, null=True, on_delete=models.PROTECT)
    content_status = models.CharField(max_length=20, default="awaiting_upload")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    purged_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["engagement", "kind", "version"], name="auditor_deliverable_version"),
            models.UniqueConstraint(fields=["engagement", "request_key"], name="auditor_deliverable_request")]


class AuditorDeliverableReview(models.Model):
    deliverable = models.ForeignKey(AuditorDeliverable, on_delete=models.PROTECT, related_name="reviews")
    outcome = models.CharField(max_length=20)
    sha256 = models.CharField(max_length=64, blank=True)
    reason = models.CharField(max_length=2000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class AuditorFilingAssertion(models.Model):
    deliverable = models.ForeignKey(AuditorDeliverable, on_delete=models.PROTECT, related_name="filing_assertions")
    status = models.CharField(max_length=32)
    sha256 = models.CharField(max_length=64)
    reason = models.CharField(max_length=2000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class AuditorReturnManifest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    engagement = models.ForeignKey(AuditorEngagement, on_delete=models.PROTECT, related_name="return_manifests")
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class AuditorRecommendation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    engagement = models.ForeignKey(AuditorEngagement, on_delete=models.PROTECT, related_name="recommendations")
    artifact = models.ForeignKey(AuditorArtifact, null=True, on_delete=models.PROTECT)
    deliverable = models.ForeignKey(AuditorDeliverable, null=True, on_delete=models.PROTECT)
    source_snapshot = models.JSONField()
    title = models.CharField(max_length=200)
    recommendation = models.CharField(max_length=4000)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, default="proposed")
    triage_request = models.JSONField(default=dict)
    task = models.OneToOneField("AuditorTask", null=True, on_delete=models.PROTECT, related_name="recommendation")
    existing_task = models.ForeignKey(RemediationTask, null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(artifact__isnull=False, deliverable__isnull=True) |
            models.Q(artifact__isnull=True, deliverable__isnull=False)), name="auditor_recommendation_source")]


class AuditorTask(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    source = models.JSONField()
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    due_date = models.DateField()
    status = models.CharField(max_length=24, default="open")
    revision = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submission = models.JSONField(default=dict)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class AuditorTaskEvent(models.Model):
    task = models.ForeignKey(AuditorTask, on_delete=models.PROTECT, related_name="events")
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=24)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "revision"], name="auditor_task_event_revision")]


class DPCOInvitationSetup(models.Model):
    digest = models.CharField(max_length=64, primary_key=True)
    invitation = models.ForeignKey(DPCOEmailInvitation, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)


class PostureAsset(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20)
    purpose = models.CharField(max_length=200, blank=True)
    identifier = models.CharField(max_length=253)
    business_impact = models.CharField(max_length=16, default="unknown")
    data_sensitivity = models.CharField(max_length=16, default="unknown")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    challenge = models.CharField(max_length=100)
    verified_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    revision = models.PositiveIntegerField(default=1)
    monitoring_enabled = models.BooleanField(default=False)
    monitoring_options = models.JSONField(default=dict)
    monitoring_cadence = models.CharField(max_length=12, default='manual')
    next_run_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","kind","identifier"],name="posture_asset_workspace_identifier")]


class CompanyWorkflowSetup(models.Model):
    workspace = models.OneToOneField(Workspace, primary_key=True, on_delete=models.PROTECT)
    data = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=1)
    completed_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)


class BusinessRiskRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    requirement = models.ForeignKey(WorkspaceRequirement, on_delete=models.PROTECT)
    likelihood = models.PositiveSmallIntegerField()
    impact = models.PositiveSmallIntegerField()
    rationale = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class WorkflowActionTask(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    control_id = models.CharField(max_length=40, blank=True)
    source_watch = models.ForeignKey(RegulatoryWatch, null=True, on_delete=models.PROTECT)
    provider_run = models.ForeignKey('ProviderCollectionRun', null=True, on_delete=models.PROTECT)
    external_run = models.ForeignKey('ExternalPostureRun', null=True, on_delete=models.PROTECT)
    source_finding_id = models.CharField(max_length=100, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    due_date = models.DateField()
    priority = models.CharField(max_length=12, default='medium')
    status = models.CharField(max_length=20, default='open')
    revision = models.PositiveIntegerField(default=1)
    history = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ProviderConnection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    provider = models.CharField(max_length=30)
    label = models.CharField(max_length=200)
    account_id = models.CharField(max_length=300, blank=True)
    config = models.JSONField(default=dict)
    external_id = models.CharField(max_length=100)
    status = models.CharField(max_length=30, default='draft')
    revision = models.PositiveIntegerField(default=1)
    authorized_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    assessment = models.ForeignKey(Assessment, null=True, on_delete=models.PROTECT)
    asset = models.ForeignKey(PostureAsset, null=True, on_delete=models.PROTECT, related_name="connections")
    cadence = models.CharField(max_length=16, default='manual')
    schedule_enabled = models.BooleanField(default=False)
    notify_on_failure = models.BooleanField(default=True)
    next_run_at = models.DateTimeField(null=True)
    last_run_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    disconnected_at = models.DateTimeField(null=True)


class ProviderCollectionRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    connection = models.ForeignKey(ProviderConnection, on_delete=models.PROTECT)
    job = models.OneToOneField(BackgroundJob, null=True, on_delete=models.PROTECT)
    connection_revision = models.PositiveIntegerField()
    status = models.CharField(max_length=24, default='queued')
    findings = models.JSONField(default=list)
    coverage = models.JSONField(default=list)
    inventory = models.JSONField(default=list)
    evidence = models.ForeignKey(Evidence, null=True, on_delete=models.PROTECT)
    summary = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)


class ExternalPostureRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    asset = models.ForeignKey(PostureAsset, on_delete=models.PROTECT)
    job = models.OneToOneField(BackgroundJob, null=True, on_delete=models.PROTECT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)


class RegulatoryImpactReview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    watch = models.ForeignKey(RegulatoryWatch, on_delete=models.PROTECT, related_name='impact_reviews')
    source_sha256 = models.CharField(max_length=64)
    what_changed = models.TextField()
    why_it_matters = models.TextField()
    recommended_action = models.TextField()
    impact = models.CharField(max_length=12)
    deadline = models.DateField(null=True)
    control_ids = models.JSONField(default=list)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
