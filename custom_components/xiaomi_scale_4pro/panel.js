/*
 * Xiaomi Body Composition Scale 4 Pro data panel.
 *
 * A dependency-free custom element loaded as an ES module by panel_custom.
 * All data flows through the integration's websocket commands
 * (xiaomi_scale_4pro/*); mutations are gated by the backend (admin user
 * plus PIN unlock token when PIN protection is enabled).
 */
"use strict";

const STRINGS = {
  en: {
    title: "Scale data", refresh: "Refresh", data: "Records", merge: "Merge users",
    allMembers: "All", guest: "Guest", smallObject: "Small object",
    ambiguousOnly: "Ambiguous only", query: "Query", loadMore: "Load more",
    time: "Time", weight: "Weight", bodyFat: "Body fat", heartRate: "Heart rate",
    assignedTo: "Assigned to", method: "Method", delete: "Delete",
    selected: "selected", bulkAssign: "Bulk assign", apply: "Apply",
    noData: "No records.", pinTitle: "PIN required", pinPrompt: "Enter PIN",
    pinUnlock: "Unlock", cancel: "Cancel", locked: "Locked", unlocked: "Unlocked",
    pinOff: "PIN off", adminRequired: "Administrator privileges are required.",
    mergeStep1: "1. Select source members (at least two)",
    mergeStep2: "2. New member profile (manual)",
    mergeStep3: "3. Scale profile slot",
    mergeStep4: "4. Confirm merge",
    name: "Name", heightCm: "Height (cm)", sex: "Sex", male: "Male", female: "Female",
    birthdate: "Date of birth", auto: "Automatic", available: "available",
    sourceSlot: "source", back: "Back", next: "Next", execute: "Execute merge",
    mergeDone: "Members merged.", assignDone: "Assignment updated.",
    deleteDone: "Records deleted.", confirmDelete: "Delete selected records permanently?",
    confirmMerge: "Merge the selected members into the new member? Source members will be removed.",
    entries: "entries", records: "records", into: "into", slot: "Slot",
    loadFailed: "Failed to load data.", chooseSources: "Select at least two source members.",
    fillProfile: "Fill name, height and birthdate of the new member.",
    chooseSlot: "Choose a scale profile slot.",
    members: "Members",
    addMember: "Add member",
    edit: "Edit",
    save: "Save",
    cancelEdit: "Cancel edit",
    confirmDeleteMember: "Delete this member profile? Their records stay in the log.",
    memberSaved: "Member saved.",
    memberDeleted: "Member deleted.",
    exportCsv: "Export CSV",
    operations: "Operations",
    noSelection: "Select at least one record first.",
    ambiguousHint: "Only records whose owner identification was ambiguous.",
  },
  "zh-Hans": {
    title: "体脂秤数据", refresh: "刷新", data: "记录", merge: "合并用户",
    allMembers: "全部", guest: "访客", smallObject: "小物件",
    ambiguousOnly: "仅歧义", query: "查询", loadMore: "加载更多",
    time: "时间", weight: "体重", bodyFat: "体脂率", heartRate: "心率",
    assignedTo: "归属", method: "方式", delete: "删除",
    selected: "已选", bulkAssign: "批量归属", apply: "应用",
    noData: "暂无记录。", pinTitle: "需要 PIN", pinPrompt: "输入 PIN",
    pinUnlock: "解锁", cancel: "取消", locked: "已锁定", unlocked: "已解锁",
    pinOff: "PIN 关闭", adminRequired: "此操作需要管理员权限。",
    mergeStep1: "1. 选择源成员（至少两个）",
    mergeStep2: "2. 新成员档案（手动填写）",
    mergeStep3: "3. 秤端档案槽位",
    mergeStep4: "4. 确认合并",
    name: "姓名", heightCm: "身高 (cm)", sex: "性别", male: "男", female: "女",
    birthdate: "出生日期", auto: "自动", available: "可选",
    sourceSlot: "源成员", back: "上一步", next: "下一步", execute: "执行合并",
    mergeDone: "合并完成。", assignDone: "归属已更新。",
    deleteDone: "记录已删除。", confirmDelete: "永久删除所选记录？",
    confirmMerge: "把所选成员合并为新成员？源成员将被删除。",
    entries: "条", records: "条记录", into: "合并为", slot: "槽位",
    loadFailed: "数据加载失败。", chooseSources: "请至少选择两个源成员。",
    fillProfile: "请填写新成员的姓名、身高和出生日期。",
    chooseSlot: "请选择一个秤端档案槽位。",
    members: "成员",
    addMember: "添加成员",
    edit: "编辑",
    save: "保存",
    cancelEdit: "取消编辑",
    confirmDeleteMember: "删除该成员档案？其记录会保留在日志中。",
    memberSaved: "成员已保存。",
    memberDeleted: "成员已删除。",
    exportCsv: "导出 CSV",
    operations: "操作",
    noSelection: "请先勾选至少一条记录。",
    ambiguousHint: "仅显示归属识别不确定的记录。",
  },
  "zh-Hant": {
    title: "體脂秤資料", refresh: "重新整理", data: "記錄", merge: "合併使用者",
    allMembers: "全部", guest: "訪客", smallObject: "小物件",
    ambiguousOnly: "僅歧義", query: "查詢", loadMore: "載入更多",
    time: "時間", weight: "體重", bodyFat: "體脂率", heartRate: "心率",
    assignedTo: "歸屬", method: "方式", delete: "刪除",
    selected: "已選", bulkAssign: "批次歸屬", apply: "套用",
    noData: "暫無記錄。", pinTitle: "需要 PIN", pinPrompt: "輸入 PIN",
    pinUnlock: "解鎖", cancel: "取消", locked: "已鎖定", unlocked: "已解鎖",
    pinOff: "PIN 關閉", adminRequired: "此操作需要管理員權限。",
    mergeStep1: "1. 選擇來源成員（至少兩個）",
    mergeStep2: "2. 新成員檔案（手動填寫）",
    mergeStep3: "3. 秤端檔案槽位",
    mergeStep4: "4. 確認合併",
    name: "姓名", heightCm: "身高 (cm)", sex: "性別", male: "男", female: "女",
    birthdate: "出生日期", auto: "自動", available: "可選",
    sourceSlot: "來源", back: "上一步", next: "下一步", execute: "執行合併",
    mergeDone: "合併完成。", assignDone: "歸屬已更新。",
    deleteDone: "記錄已刪除。", confirmDelete: "永久刪除所選記錄？",
    confirmMerge: "把所選成員合併為新成員？來源成員將被刪除。",
    entries: "筆", records: "筆記錄", into: "合併為", slot: "槽位",
    loadFailed: "資料載入失敗。", chooseSources: "請至少選擇兩個來源成員。",
    fillProfile: "請填寫新成員的姓名、身高和出生日期。",
    chooseSlot: "請選擇一個秤端檔案槽位。",
    members: "成員",
    addMember: "新增成員",
    edit: "編輯",
    save: "儲存",
    cancelEdit: "取消編輯",
    confirmDeleteMember: "刪除該成員檔案？其記錄會保留在日誌中。",
    memberSaved: "成員已儲存。",
    memberDeleted: "成員已刪除。",
    exportCsv: "匯出 CSV",
    operations: "操作",
    noSelection: "請先勾選至少一筆記錄。",
    ambiguousHint: "僅顯示歸屬識別不確定的記錄。",
  },
  fr: {
    title: "Données de la balance", refresh: "Actualiser", data: "Enregistrements", merge: "Fusionner",
    allMembers: "Tous", guest: "Invité", smallObject: "Petit objet",
    ambiguousOnly: "Ambiguës seulement", query: "Rechercher", loadMore: "Charger plus",
    time: "Heure", weight: "Poids", bodyFat: "Grasse", heartRate: "Cœur",
    assignedTo: "Attribué à", method: "Méthode", delete: "Supprimer",
    selected: "sélectionnés", bulkAssign: "Attribuer en lot", apply: "Appliquer",
    noData: "Aucun enregistrement.", pinTitle: "Code PIN requis", pinPrompt: "Saisir le code PIN",
    pinUnlock: "Déverrouiller", cancel: "Annuler", locked: "Verrouillé", unlocked: "Déverrouillé",
    pinOff: "PIN désactivé", adminRequired: "Privilèges administrateur requis.",
    mergeStep1: "1. Membres sources (au moins deux)",
    mergeStep2: "2. Nouveau profil (manuel)",
    mergeStep3: "3. Emplacement de profil",
    mergeStep4: "4. Confirmer la fusion",
    name: "Nom", heightCm: "Taille (cm)", sex: "Sexe", male: "Homme", female: "Femme",
    birthdate: "Date de naissance", auto: "Automatique", available: "libre",
    sourceSlot: "source", back: "Retour", next: "Suivant", execute: "Fusionner",
    mergeDone: "Membres fusionnés.", assignDone: "Attribution mise à jour.",
    deleteDone: "Enregistrements supprimés.", confirmDelete: "Supprimer définitivement les enregistrements sélectionnés ?",
    confirmMerge: "Fusionner les membres sélectionnés ? Les membres sources seront supprimés.",
    entries: "entrées", records: "enregistrements", into: "en", slot: "Emplacement",
    loadFailed: "Échec du chargement.", chooseSources: "Sélectionnez au moins deux membres sources.",
    fillProfile: "Renseignez nom, taille et date de naissance.",
    chooseSlot: "Choisissez un emplacement de profil.",
    members: "Membres",
    addMember: "Ajouter un membre",
    edit: "Modifier",
    save: "Enregistrer",
    cancelEdit: "Annuler la modification",
    confirmDeleteMember: "Supprimer ce profil ? Ses enregistrements restent dans le journal.",
    memberSaved: "Membre enregistré.",
    memberDeleted: "Membre supprimé.",
    exportCsv: "Exporter CSV",
    operations: "Opérations",
    noSelection: "Sélectionnez d'abord au moins un enregistrement.",
    ambiguousHint: "Uniquement les enregistrements dont l'identification est ambiguë.",
  },
  ja: {
    title: "体組成計データ", refresh: "更新", data: "記録", merge: "メンバー統合",
    allMembers: "すべて", guest: "ゲスト", smallObject: "小物",
    ambiguousOnly: "あいまいののみ", query: "照会", loadMore: "さらに読み込む",
    time: "時刻", weight: "体重", bodyFat: "体脂肪率", heartRate: "心拍数",
    assignedTo: "割り当て先", method: "方式", delete: "削除",
    selected: "選択中", bulkAssign: "一括割り当て", apply: "適用",
    noData: "記録がありません。", pinTitle: "PIN が必要です", pinPrompt: "PIN を入力",
    pinUnlock: "ロック解除", cancel: "キャンセル", locked: "ロック中", unlocked: "ロック解除済み",
    pinOff: "PIN オフ", adminRequired: "管理者権限が必要です。",
    mergeStep1: "1. 元のメンバーを選択（2件以上）",
    mergeStep2: "2. 新しいメンバー情報（手入力）",
    mergeStep3: "3. プロファイルスロット",
    mergeStep4: "4. 統合の確認",
    name: "名前", heightCm: "身長 (cm)", sex: "性別", male: "男性", female: "女性",
    birthdate: "生年月日", auto: "自動", available: "空き",
    sourceSlot: "元メンバー", back: "戻る", next: "次へ", execute: "統合する",
    mergeDone: "メンバーを統合しました。", assignDone: "割り当てを更新しました。",
    deleteDone: "記録を削除しました。", confirmDelete: "選択した記録を永久に削除しますか？",
    confirmMerge: "選択したメンバーを統合しますか？元のメンバーは削除されます。",
    entries: "件", records: "件の記録", into: "へ統合", slot: "スロット",
    loadFailed: "読み込みに失敗しました。", chooseSources: "元のメンバーを2件以上選択してください。",
    fillProfile: "新しいメンバーの名前・身長・生年月日を入力してください。",
    chooseSlot: "プロファイルスロットを選択してください。",
    members: "メンバー",
    addMember: "メンバーを追加",
    edit: "編集",
    save: "保存",
    cancelEdit: "編集をキャンセル",
    confirmDeleteMember: "このメンバーを削除しますか？記録はログに残ります。",
    memberSaved: "メンバーを保存しました。",
    memberDeleted: "メンバーを削除しました。",
    exportCsv: "CSV をエクスポート",
    operations: "操作",
    noSelection: "まず1件以上の記録を選択してください。",
    ambiguousHint: "所有者の識別があいまいな記録のみ表示します。",
  },
  ko: {
    title: "체중계 데이터", refresh: "새로고침", data: "기록", merge: "구성원 병합",
    allMembers: "전체", guest: "게스트", smallObject: "작은 물체",
    ambiguousOnly: "애매한 항목만", query: "조회", loadMore: "더 불러오기",
    time: "시간", weight: "체중", bodyFat: "체지방률", heartRate: "심박수",
    assignedTo: "할당", method: "방식", delete: "삭제",
    selected: "선택됨", bulkAssign: "일괄 할당", apply: "적용",
    noData: "기록이 없습니다.", pinTitle: "PIN 필요", pinPrompt: "PIN 입력",
    pinUnlock: "잠금 해제", cancel: "취소", locked: "잠김", unlocked: "잠금 해제됨",
    pinOff: "PIN 꺼짐", adminRequired: "관리자 권한이 필요합니다.",
    mergeStep1: "1. 원본 구성원 선택 (2개 이상)",
    mergeStep2: "2. 새 구성원 프로필 (직접 입력)",
    mergeStep3: "3. 프로필 슬롯",
    mergeStep4: "4. 병합 확인",
    name: "이름", heightCm: "키 (cm)", sex: "성별", male: "남성", female: "여성",
    birthdate: "생년월일", auto: "자동", available: "비어 있음",
    sourceSlot: "원본", back: "이전", next: "다음", execute: "병합 실행",
    mergeDone: "구성원을 병합했습니다.", assignDone: "할당을 업데이트했습니다.",
    deleteDone: "기록을 삭제했습니다.", confirmDelete: "선택한 기록을 영구 삭제할까요?",
    confirmMerge: "선택한 구성원을 병합할까요? 원본 구성원은 삭제됩니다.",
    entries: "개", records: "개 기록", into: "(으)로 병합", slot: "슬롯",
    loadFailed: "데이터를 불러오지 못했습니다.", chooseSources: "원본 구성원을 2개 이상 선택하세요.",
    fillProfile: "새 구성원의 이름, 키, 생년월일을 입력하세요.",
    chooseSlot: "프로필 슬롯을 선택하세요.",
    members: "구성원",
    addMember: "구성원 추가",
    edit: "수정",
    save: "저장",
    cancelEdit: "수정 취소",
    confirmDeleteMember: "이 구성원을 삭제할까요? 기록은 로그에 유지됩니다.",
    memberSaved: "구성원을 저장했습니다.",
    memberDeleted: "구성원을 삭제했습니다.",
    exportCsv: "CSV 내보내기",
    operations: "작업",
    noSelection: "먼저 기록을 하나 이상 선택하세요.",
    ambiguousHint: "소유자 식별이 불확실한 기록만 표시합니다.",
  },
  es: {
    title: "Datos de la báscula", refresh: "Actualizar", data: "Registros", merge: "Fusionar",
    allMembers: "Todos", guest: "Invitado", smallObject: "Objeto pequeño",
    ambiguousOnly: "Solo ambiguos", query: "Consultar", loadMore: "Cargar más",
    time: "Hora", weight: "Peso", bodyFat: "Grasa", heartRate: "Latido",
    assignedTo: "Asignado a", method: "Método", delete: "Eliminar",
    selected: "seleccionados", bulkAssign: "Asignar en lote", apply: "Aplicar",
    noData: "Sin registros.", pinTitle: "PIN requerido", pinPrompt: "Introduce el PIN",
    pinUnlock: "Desbloquear", cancel: "Cancelar", locked: "Bloqueado", unlocked: "Desbloqueado",
    pinOff: "PIN desactivado", adminRequired: "Se requieren privilegios de administrador.",
    mergeStep1: "1. Miembros de origen (al menos dos)",
    mergeStep2: "2. Nuevo perfil (manual)",
    mergeStep3: "3. Espacio de perfil",
    mergeStep4: "4. Confirmar fusión",
    name: "Nombre", heightCm: "Altura (cm)", sex: "Sexo", male: "Hombre", female: "Mujer",
    birthdate: "Fecha de nacimiento", auto: "Automático", available: "libre",
    sourceSlot: "origen", back: "Atrás", next: "Siguiente", execute: "Fusionar",
    mergeDone: "Miembros fusionados.", assignDone: "Asignación actualizada.",
    deleteDone: "Registros eliminados.", confirmDelete: "¿Eliminar definitivamente los registros seleccionados?",
    confirmMerge: "¿Fusionar los miembros seleccionados? Los de origen se eliminarán.",
    entries: "entradas", records: "registros", into: "en", slot: "Espacio",
    loadFailed: "Error al cargar los datos.", chooseSources: "Selecciona al menos dos miembros de origen.",
    fillProfile: "Completa nombre, altura y fecha de nacimiento.",
    chooseSlot: "Elige un espacio de perfil.",
    members: "Miembros",
    addMember: "Añadir miembro",
    edit: "Editar",
    save: "Guardar",
    cancelEdit: "Cancelar edición",
    confirmDeleteMember: "¿Eliminar este perfil? Sus registros permanecerán en el registro.",
    memberSaved: "Miembro guardado.",
    memberDeleted: "Miembro eliminado.",
    exportCsv: "Exportar CSV",
    operations: "Operaciones",
    noSelection: "Selecciona primero al menos un registro.",
    ambiguousHint: "Solo registros cuya identificación fue ambigua.",
  },
};

function langOf(hass) {
  const code = (hass && hass.language) || "en";
  if (/^zh-Hant|^zh-TW|^zh-HK/i.test(code)) return "zh-Hant";
  if (/^zh/i.test(code)) return "zh-Hans";
  for (const lang of ["fr", "ja", "ko", "es"]) {
    if (code.toLowerCase().startsWith(lang)) return lang;
  }
  return "en";
}

function esc(value) {
  return String(value == null ? "" : value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

// Shared with the trend panel (trend.js imports these from this module).
export { STRINGS, langOf, esc };

class XiaomiScalePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._ready = false;
    this._lang = "en";
    this._mac = null;
    this._scales = [];
    this._members = [];
    this._slots = [];
    this._entries = [];
    this._total = 0;
    this._selected = new Set();
    this._pinEnabled = false;
    this._pinToken = null;
    this._pinExpiry = 0;
    this._view = null;
    this._mergeStep = 1;
    this._mergeSources = new Set();
    this._mergeSlot = 0;
    this._editingMemberId = null;
    this._unsubscribe = null;
    this._pinResolver = null;
  }

  set hass(hass) {
    this._hass = hass;
    const lang = langOf(hass);
    const langChanged = this._ready && lang !== this._lang;
    this._lang = lang;
    if (!this._ready) {
      this._ready = true;
      this._render();
      this._init().catch((err) => this._toast(err && err.message ? err.message : String(err)));
    } else if (langChanged) {
      this._applyI18n();
      this._loadMembers().catch(() => {});
      this._renderRows();
      this._renderMergeSources();
      this._updateMergeStepUi();
    }
  }

  get hass() {
    return this._hass;
  }

  t(key) {
    const dict = STRINGS[this._lang] || STRINGS.en;
    return dict[key] || STRINGS.en[key] || key;
  }

  disconnectedCallback() {
    if (this._unsubscribe) {
      try { this._unsubscribe(); } catch (_) { /* ignore */ }
      this._unsubscribe = null;
    }
  }

  _render() {
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; height: 100%; overflow: auto; background: var(--primary-background-color, #111); color: var(--primary-text-color, #eee); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
        .wrap { padding: 16px; max-width: 1280px; margin: 0 auto; }
        header { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
        h2 { margin: 0 12px 0 0; font-size: 20px; }
        select, input, button { font: inherit; color: var(--primary-text-color, #eee); background: var(--secondary-background-color, #222); border: 1px solid var(--divider-color, #444); border-radius: 6px; padding: 6px 8px; }
        button { cursor: pointer; background: var(--primary-color, #03a9f4); color: #fff; border: none; }
        button.secondary { background: var(--secondary-background-color, #333); color: var(--primary-text-color, #eee); border: 1px solid var(--divider-color, #444); }
        button:disabled { opacity: .45; cursor: not-allowed; }
        .tabs { display: flex; gap: 8px; margin-bottom: 12px; }
        .tab.active { outline: 2px solid var(--primary-color, #03a9f4); }
        .filters, .bulk { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
        table { width: 100%; border-collapse: collapse; background: var(--card-background-color, #1c1c1c); border-radius: 8px; overflow: hidden; }
        th, td { padding: 8px; text-align: left; border-bottom: 1px solid var(--divider-color, #333); vertical-align: middle; }
        th { position: sticky; top: 0; background: var(--secondary-background-color, #262626); }
        .ambig { color: #ffb74d; font-weight: bold; }
        .err { color: #ff8a80; min-height: 20px; margin: 8px 0; white-space: pre-wrap; }
        .toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); background: var(--primary-color, #03a9f4); color: #fff; padding: 10px 16px; border-radius: 8px; display: none; z-index: 50; }
        .modal { position: fixed; inset: 0; background: rgba(0,0,0,.5); display: none; align-items: center; justify-content: center; z-index: 60; }
        .modal.open { display: flex; }
        .modal .card { background: var(--card-background-color, #222); padding: 20px; border-radius: 12px; min-width: 280px; }
        .slots { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
        .slot { text-align: left; }
        .slot.selected { outline: 3px solid var(--primary-color, #03a9f4); }
        .slot:disabled { opacity: .5; }
        .field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; max-width: 320px; }
        .sources label { display: flex; gap: 8px; align-items: center; padding: 6px 0; }
        .step-inactive { opacity: .45; pointer-events: none; }
        .invalid { border-color: #ef5350 !important; outline: 1px solid #ef5350; }
      </style>
      <div class="wrap">
        <header>
          <h2 data-i18n="title"></h2>
          <select id="scaleSelect"></select>
          <button id="refreshBtn" class="secondary"></button>
          <span id="pinState"></span>
        </header>
        <div class="tabs">
          <button id="tabData" class="tab secondary"></button>
          <button id="tabMembers" class="tab secondary"></button>
          <button id="tabMerge" class="tab secondary"></button>
        </div>
        <div class="err" id="errorBox"></div>
        <section id="dataView">
          <div class="filters">
            <select id="memberFilter"></select>
            <label id="ambigLabel"><input type="checkbox" id="ambigFilter"> <span data-i18n="ambiguousOnly"></span></label>
            <input type="datetime-local" id="startFilter">
            <input type="datetime-local" id="endFilter">
            <select id="limitFilter">
              <option value="50">50</option><option value="100">100</option><option value="200">200</option><option value="500">500</option>
            </select>
            <button id="queryBtn"></button>
            <span id="selectedInfo" style="margin-left:auto"></span>
            <button id="settingsBtn" class="secondary"></button>
          </div>
          <table>
            <thead><tr>
              <th><input type="checkbox" id="checkAll"></th>
              <th data-i18n="time"></th><th data-i18n="weight"></th><th data-i18n="bodyFat"></th>
              <th data-i18n="heartRate"></th><th data-i18n="assignedTo"></th><th data-i18n="method"></th>
              <th></th>
            </tr></thead>
            <tbody id="rows"></tbody>
          </table>
          <div style="margin-top:12px">
            <span id="totalInfo"></span>
            <button id="loadMoreBtn" class="secondary"></button>
          </div>
        </section>
        <section id="mergeView" hidden>
          <div id="mergeStep1" class="sources"></div>
          <div id="mergeStep2">
            <h4 data-i18n="mergeStep2"></h4>
            <label class="field"><span data-i18n="name"></span><input id="mergeName" type="text"></label>
            <label class="field"><span data-i18n="heightCm"></span><input id="mergeHeight" type="number" min="50" max="300" step="1"></label>
            <label class="field"><span data-i18n="sex"></span>
              <select id="mergeSex"><option value="male"></option><option value="female"></option></select>
            </label>
            <label class="field"><span data-i18n="birthdate"></span><input id="mergeBirthdate" type="date"></label>
          </div>
          <div id="mergeStep3"><h4 data-i18n="mergeStep3"></h4><div class="slots" id="slotGrid"></div></div>
          <div id="mergeStep4"><h4 data-i18n="mergeStep4"></h4><p id="mergeSummary"></p></div>
          <div style="display:flex;gap:8px;margin-top:16px">
            <button id="mergeBack" class="secondary"></button>
            <button id="mergeNext"></button>
          </div>
        </section>
        <section id="membersView" hidden>
          <h3 data-i18n="members"></h3>
          <div id="memberList"></div>
          <div style="text-align:center;margin-top:12px">
            <button id="addMemberBtn" class="secondary">+</button>
          </div>
        </section>
        <div class="modal" id="memberModal">
          <div class="card">
            <h4 id="memberFormTitle"></h4>
            <label class="field"><span data-i18n="name"></span><input id="memberName" type="text"></label>
            <label class="field"><span data-i18n="heightCm"></span><input id="memberHeight" type="number" min="50" max="300" step="1"></label>
            <label class="field"><span data-i18n="sex"></span>
              <select id="memberSex"><option value="male"></option><option value="female"></option></select>
            </label>
            <label class="field"><span data-i18n="birthdate"></span><input id="memberBirthdate" type="date"></label>
            <label class="field"><span data-i18n="slot"></span><select id="memberSlot"></select></label>
            <div style="display:flex;gap:8px">
              <button id="saveMemberBtn"></button>
              <button id="cancelEditBtn" class="secondary"></button>
            </div>
          </div>
        </div>
        <div class="modal" id="opsModal">
          <div class="card">
            <h3><span data-i18n="operations"></span> · <span id="opsCount"></span></h3>
            <div style="display:flex;gap:8px;align-items:flex-end;margin-bottom:14px">
              <label class="field" style="margin-bottom:0"><span data-i18n="assignedTo"></span><select id="opsAssignSelect"></select></label>
              <button id="opsAssignBtn"></button>
            </div>
            <div style="margin-bottom:12px"><button id="opsDeleteBtn" class="secondary"></button></div>
            <div style="margin-bottom:12px"><button id="opsExportBtn" class="secondary"></button></div>
            <div><button id="opsCancelBtn" class="secondary"></button></div>
          </div>
        </div>
        <div class="modal" id="pinModal">
          <div class="card">
            <h3 data-i18n="pinTitle"></h3>
            <label class="field"><span data-i18n="pinPrompt"></span><input id="pinInput" type="password"></label>
            <div style="display:flex;gap:8px">
              <button id="pinOk"></button>
              <button id="pinCancel" class="secondary"></button>
            </div>
          </div>
        </div>
        <div class="toast" id="toast"></div>
      </div>`;
    this._applyI18n();
    this._bind();
    this._initDateBounds();
    this._validateMemberForm();
    this._showView("data");
  }

  _initDateBounds() {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    for (const id of ["memberBirthdate", "mergeBirthdate"]) {
      const el = this.shadowRoot.getElementById(id);
      if (el) {
        el.min = "1900-01-01";
        el.max = today;
      }
    }
  }

  _isValidBirthdate(value) {
    if (!value) return false;
    const parsed = new Date(`${value}T00:00:00`);
    if (Number.isNaN(parsed.getTime())) return false;
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return parsed <= today && parsed >= new Date(1900, 0, 1);
  }

  _memberFormValid() {
    const root = this.shadowRoot;
    const name = root.getElementById("memberName").value.trim();
    const height = Number(root.getElementById("memberHeight").value);
    const birthdate = root.getElementById("memberBirthdate").value;
    return {
      name: name.length > 0,
      height: height >= 50 && height <= 300,
      birthdate: this._isValidBirthdate(birthdate),
    };
  }

  _validateMemberForm() {
    const root = this.shadowRoot;
    if (!root.getElementById("memberName")) return true;
    const validity = this._memberFormValid();
    for (const [field, ok] of Object.entries(validity)) {
      const el = root.getElementById(
        field === "name" ? "memberName" : field === "height" ? "memberHeight" : "memberBirthdate"
      );
      if (el) el.classList.toggle("invalid", !ok);
    }
    const allValid = Object.values(validity).every(Boolean);
    const saveBtn = root.getElementById("saveMemberBtn");
    if (saveBtn) saveBtn.disabled = !allValid;
    return allValid;
  }

  _mergeProfileValid() {
    const root = this.shadowRoot;
    const name = root.getElementById("mergeName")?.value.trim() || "";
    const height = Number(root.getElementById("mergeHeight")?.value);
    const birthdate = root.getElementById("mergeBirthdate")?.value || "";
    return {
      name: name.length > 0,
      height: height >= 50 && height <= 300,
      birthdate: this._isValidBirthdate(birthdate),
    };
  }

  _validateMergeForm() {
    const root = this.shadowRoot;
    if (!root.getElementById("mergeName")) return true;
    const validity = this._mergeProfileValid();
    const ids = { name: "mergeName", height: "mergeHeight", birthdate: "mergeBirthdate" };
    for (const [field, ok] of Object.entries(validity)) {
      root.getElementById(ids[field])?.classList.toggle("invalid", !ok);
    }
    const allValid = Object.values(validity).every(Boolean);
    if (this._mergeStep === 2) {
      const nextBtn = root.getElementById("mergeNext");
      if (nextBtn) nextBtn.disabled = !allValid;
    }
    return allValid;
  }

  _applyI18n() {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = this.t(el.getAttribute("data-i18n"));
    });
    root.getElementById("refreshBtn").textContent = this.t("refresh");
    root.getElementById("tabData").textContent = this.t("data");
    root.getElementById("tabMembers").textContent = this.t("members");
    root.getElementById("tabMerge").textContent = this.t("merge");
    root.getElementById("queryBtn").textContent = this.t("query");
    root.getElementById("settingsBtn").textContent = this.t("operations");
    root.getElementById("opsAssignBtn").textContent = this.t("apply");
    root.getElementById("opsDeleteBtn").textContent = this.t("delete");
    root.getElementById("opsExportBtn").textContent = this.t("exportCsv");
    root.getElementById("opsCancelBtn").textContent = this.t("cancel");
    root.getElementById("ambigLabel").title = this.t("ambiguousHint");
    root.getElementById("addMemberBtn").title = this.t("addMember");
    root.getElementById("memberFormTitle").textContent = this.t(
      this._editingMemberId ? "edit" : "addMember"
    );
    root.getElementById("loadMoreBtn").textContent = this.t("loadMore");
    root.getElementById("pinOk").textContent = this.t("pinUnlock");
    root.getElementById("pinCancel").textContent = this.t("cancel");
    root.getElementById("mergeBack").textContent = this.t("back");
    root.getElementById("mergeSex").options[0].textContent = this.t("male");
    root.getElementById("mergeSex").options[1].textContent = this.t("female");
    root.getElementById("saveMemberBtn").textContent = this.t(
      this._editingMemberId ? "save" : "addMember"
    );
    root.getElementById("cancelEditBtn").textContent = this.t("cancelEdit");
    root.getElementById("memberSex").options[0].textContent = this.t("male");
    root.getElementById("memberSex").options[1].textContent = this.t("female");
    this._updatePinState();
    this._updateMergeStepUi();
  }

  _bind() {
    const root = this.shadowRoot;
    const $ = (id) => root.getElementById(id);
    $("refreshBtn").addEventListener("click", () => this._reloadAll());
    $("scaleSelect").addEventListener("change", (ev) => {
      this._mac = ev.target.value;
      this._selected.clear();
      this._pinToken = null;
      this._reloadAll();
    });
    $("tabData").addEventListener("click", () => this._showView("data"));
    $("tabMembers").addEventListener("click", () => this._showView("members"));
    $("tabMerge").addEventListener("click", () => this._showView("merge"));
    $("settingsBtn").addEventListener("click", () => this._openOpsModal());
    $("opsAssignBtn").addEventListener("click", async () => {
      const target = $("opsAssignSelect").value;
      this._closeOpsModal();
      await this._assign([...this._selected], target);
      this._selected.clear();
      this._renderRows();
    });
    $("opsDeleteBtn").addEventListener("click", async () => {
      const ids = [...this._selected];
      this._closeOpsModal();
      await this._delete(ids);
    });
    $("opsExportBtn").addEventListener("click", () => {
      this._closeOpsModal();
      this._exportSelectedCsv();
    });
    $("opsCancelBtn").addEventListener("click", () => this._closeOpsModal());
    $("addMemberBtn").addEventListener("click", () => {
      this._resetMemberForm();
      this._openMemberModal();
      $("memberName").focus();
    });
    for (const id of ["memberName", "memberHeight", "memberBirthdate"]) {
      $(id).addEventListener("input", () => this._validateMemberForm());
    }
    for (const id of ["mergeName", "mergeHeight", "mergeBirthdate"]) {
      $(id).addEventListener("input", () => this._validateMergeForm());
    }
    $("queryBtn").addEventListener("click", () => this._loadEntries(true));
    $("loadMoreBtn").addEventListener("click", () => this._loadEntries(false));
    $("checkAll").addEventListener("change", (ev) => {
      this._entries.forEach((e) => {
        if (ev.target.checked) this._selected.add(e.log_id);
        else this._selected.delete(e.log_id);
      });
      this._renderRows();
    });
    $("saveMemberBtn").addEventListener("click", () => this._saveMember());
    $("cancelEditBtn").addEventListener("click", () => {
      this._closeMemberModal();
      this._resetMemberForm();
    });
    $("pinOk").addEventListener("click", () => this._resolvePin(true));
    $("pinCancel").addEventListener("click", () => this._resolvePin(false));
    $("pinInput").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") this._resolvePin(true);
      if (ev.key === "Escape") this._resolvePin(false);
    });
    $("mergeBack").addEventListener("click", () => {
      if (this._mergeStep > 1) {
        this._mergeStep -= 1;
        this._invalidateMergeAfter(this._mergeStep);
      }
    });
    $("mergeNext").addEventListener("click", () => this._mergeNext());
  }

  async _init() {
    const data = await this._call("xiaomi_scale_4pro/scales", {});
    this._scales = data.scales || [];
    const select = this.shadowRoot.getElementById("scaleSelect");
    select.innerHTML = this._scales
      .map((s) => `<option value="${esc(s.mac)}">${esc(s.title)} (${esc(s.mac)})</option>`)
      .join("");
    select.style.display = this._scales.length > 1 ? "" : "none";
    if (this._scales.length) this._mac = this._scales[0].mac;
    if (this._scales.length) this._pinEnabled = !!this._scales[0].pin_enabled;
    await this._loadMembers();
    await this._loadEntries(true);
    this._subscribeEvents();
  }

  async _reloadAll() {
    try {
      const data = await this._call("xiaomi_scale_4pro/scales", {});
      this._scales = data.scales || [];
      const found = this._scales.find((s) => s.mac === this._mac);
      this._pinEnabled = found ? !!found.pin_enabled : false;
      this._updatePinState();
      await this._loadMembers();
      await this._loadEntries(true);
    } catch (err) {
      this._toast(this._errText(err));
    }
  }

  _subscribeEvents() {
    try {
      const done = this._hass.connection.subscribeMessage(
        () => { if (this._view === "data") this._loadEntries(true).catch(() => {}); },
        { type: "subscribe_events", event_type: "xiaomi_scale_4pro_weigh_in" }
      );
      if (done && typeof done.then === "function") {
        done.then((unsub) => { this._unsubscribe = unsub; }).catch(() => {});
      }
    } catch (_) { /* live refresh is optional */ }
  }

  _call(type, data) {
    return this._hass.connection.sendMessagePromise({ type, ...data });
  }

  _errText(err) {
    if (err && err.message) return err.message;
    return this.t("loadFailed");
  }

  _toast(message) {
    const box = this.shadowRoot.getElementById("errorBox");
    if (box) box.textContent = message || "";
  }

  _clearMergeAfter(step) {
    // Only the current and earlier steps keep their data; anything entered
    // for later steps is discarded so a new pass never inherits stale input.
    const root = this.shadowRoot;
    if (step < 2) {
      for (const id of ["mergeName", "mergeHeight", "mergeBirthdate"]) {
        const el = root.getElementById(id);
        if (el) {
          el.value = "";
          el.classList.remove("invalid");
        }
      }
      const sex = root.getElementById("mergeSex");
      if (sex) sex.value = "male";
    }
    if (step < 3) {
      this._mergeSlot = 0;
    }
  }

  _invalidateMergeAfter(step) {
    this._clearMergeAfter(step);
    this._updateMergeStepUi();
  }

  _resetMergeState() {
    this._mergeStep = 1;
    this._mergeSources.clear();
    this._clearMergeAfter(1);
    this._updateMergeStepUi();
    this._renderMergeSources();
  }

  _destroyViewState(view) {
    if (view === "merge") this._resetMergeState();
    else if (view === "members") {
      this._closeMemberModal();
      this._resetMemberForm();
    }
    else if (view === "data") {
      this._selected.clear();
      this._renderRows();
    }
  }

  _showView(view) {
    if (view === this._view) {
      if (view === "merge") this._renderMergeSources();
      if (view === "members") this._renderMembers();
      return;
    }
    // Switching tabs destroys the outgoing tab's held state (merge wizard
    // progress, record selection, member edit form) instead of keeping it.
    if (this._view) this._destroyViewState(this._view);
    this._view = view;
    const root = this.shadowRoot;
    root.getElementById("dataView").hidden = view !== "data";
    root.getElementById("membersView").hidden = view !== "members";
    root.getElementById("mergeView").hidden = view !== "merge";
    root.getElementById("tabData").classList.toggle("active", view === "data");
    root.getElementById("tabMembers").classList.toggle("active", view === "members");
    root.getElementById("tabMerge").classList.toggle("active", view === "merge");
    if (view === "merge") this._resetMergeState();
    if (view === "members") this._renderMembers();
  }

  _updatePinState() {
    const el = this.shadowRoot.getElementById("pinState");
    if (!el) return;
    if (!this._pinEnabled) el.textContent = this.t("pinOff");
    else el.textContent = this._pinToken && Date.now() < this._pinExpiry ? this.t("unlocked") : this.t("locked");
  }

  _promptPin() {
    return new Promise((resolve) => {
      this._pinResolver = resolve;
      const modal = this.shadowRoot.getElementById("pinModal");
      const input = this.shadowRoot.getElementById("pinInput");
      input.value = "";
      modal.classList.add("open");
      setTimeout(() => input.focus(), 30);
    });
  }

  _resolvePin(ok) {
    const modal = this.shadowRoot.getElementById("pinModal");
    modal.classList.remove("open");
    const input = this.shadowRoot.getElementById("pinInput");
    const value = ok ? input.value : null;
    input.value = "";
    if (this._pinResolver) {
      const resolve = this._pinResolver;
      this._pinResolver = null;
      resolve(value);
    }
  }

  async _ensurePin(destructive) {
    if (!this._pinEnabled) return true;
    if (destructive && this._hass.user && !this._hass.user.is_admin) {
      this._toast(this.t("adminRequired"));
      return false;
    }
    if (this._pinToken && Date.now() < this._pinExpiry) return true;
    const pin = await this._promptPin();
    if (!pin) return false;
    try {
      const result = await this._call("xiaomi_scale_4pro/unlock", { mac: this._mac, pin });
      this._pinToken = result.token;
      this._pinExpiry = Date.now() + (result.expires_in || 300) * 1000;
      this._updatePinState();
      return true;
    } catch (err) {
      this._toast(this._errText(err));
      return false;
    }
  }

  _authPayload() {
    return this._pinEnabled ? { pin_token: this._pinToken } : {};
  }

  _memberOptions(selectedId) {
    const nameCounts = new Map();
    this._members.forEach((m) => nameCounts.set(m.name, (nameCounts.get(m.name) || 0) + 1));
    const opts = this._members.map((m) => {
      const suffix = nameCounts.get(m.name) > 1 ? ` (#${String(m.id).slice(0, 4)})` : "";
      const sel = m.id === selectedId ? " selected" : "";
      return `<option value="${esc(m.id)}"${sel}>${esc(m.name)}${suffix}</option>`;
    });
    opts.push(`<option value="guest"${selectedId === "guest" ? " selected" : ""}>${esc(this.t("guest"))}</option>`);
    opts.push(`<option value="small_object"${selectedId === "small_object" ? " selected" : ""}>${esc(this.t("smallObject"))}</option>`);
    return opts.join("");
  }

  async _loadMembers() {
    const data = await this._call("xiaomi_scale_4pro/members", { mac: this._mac });
    this._members = data.members || [];
    this._slots = data.slots || [];
    const filter = this.shadowRoot.getElementById("memberFilter");
    const current = filter.value;
    filter.innerHTML = `<option value="">${esc(this.t("allMembers"))} (${esc(this.t("guest"))}/${esc(this.t("smallObject"))})</option>` + this._memberOptions("");
    // _memberOptions always appends guest/small_object; the all-option on top is fine.
    if (current) filter.value = current;
    const opsSelect = this.shadowRoot.getElementById("opsAssignSelect");
    if (opsSelect) opsSelect.innerHTML = this._memberOptions("");
    this._renderMergeSources();
    if (this._view === "members") this._renderMembers();
  }

  _filterParams(offset) {
    const root = this.shadowRoot;
    const toUnix = (id) => {
      const v = root.getElementById(id).value;
      return v ? Math.floor(new Date(v).getTime() / 1000) : undefined;
    };
    const params = {
      mac: this._mac,
      offset,
      limit: Number(root.getElementById("limitFilter").value || 50),
      ambiguous_only: root.getElementById("ambigFilter").checked,
    };
    const member = root.getElementById("memberFilter").value;
    if (member) params.member = member;
    const start = toUnix("startFilter");
    const end = toUnix("endFilter");
    if (start !== undefined) params.start_time = start;
    if (end !== undefined) params.end_time = end;
    return params;
  }

  async _loadEntries(reset) {
    try {
      const offset = reset ? 0 : this._entries.length;
      const data = await this._call("xiaomi_scale_4pro/logcat", this._filterParams(offset));
      this._total = data.total || 0;
      const fresh = data.entries || [];
      this._entries = reset ? fresh : this._entries.concat(fresh);
      this._toast("");
      this._renderRows();
    } catch (err) {
      this._toast(this._errText(err));
    }
  }

  _renderRows() {
    const tbody = this.shadowRoot.getElementById("rows");
    if (!this._entries.length) {
      tbody.innerHTML = `<tr><td colspan="8">${esc(this.t("noData"))}</td></tr>`;
    } else {
      tbody.innerHTML = this._entries.map((e) => `
        <tr>
          <td><input type="checkbox" data-check="${e.log_id}" ${this._selected.has(e.log_id) ? "checked" : ""}></td>
          <td>${esc(e.time_iso)}</td>
          <td>${e.weight} kg</td>
          <td>${e.body_fat != null ? e.body_fat + "%" : "—"}</td>
          <td>${e.heart_rate != null ? e.heart_rate : "—"}</td>
          <td><select data-assign="${e.log_id}">${this._memberOptions(e.assigned_to)}</select></td>
          <td>${esc(e.method)}${e.ambiguous ? ` <span class="ambig">⚠</span>` : ""}</td>
          <td><button class="secondary" data-del="${e.log_id}">${esc(this.t("delete"))}</button></td>
        </tr>`).join("");
    }
    tbody.querySelectorAll("[data-check]").forEach((el) => {
      el.addEventListener("change", () => {
        const id = Number(el.getAttribute("data-check"));
        if (el.checked) this._selected.add(id);
        else this._selected.delete(id);
        this._updateSelectedInfo();
      });
    });
    tbody.querySelectorAll("[data-assign]").forEach((el) => {
      el.addEventListener("change", () => this._assign([Number(el.getAttribute("data-assign"))], el.value));
    });
    tbody.querySelectorAll("[data-del]").forEach((el) => {
      el.addEventListener("click", () => this._delete([Number(el.getAttribute("data-del"))]));
    });
    this._updateSelectedInfo();
    this.shadowRoot.getElementById("totalInfo").textContent =
      `${this._entries.length} / ${this._total} ${this.t("entries")}`;
    this.shadowRoot.getElementById("loadMoreBtn").style.display =
      this._entries.length < this._total ? "" : "none";
  }

  _updateSelectedInfo() {
    const el = this.shadowRoot.getElementById("selectedInfo");
    if (el) el.textContent = `${this._selected.size} ${this.t("selected")}`;
  }

  async _assign(logIds, target) {
    if (!(await this._ensurePin(false))) return;
    try {
      await this._call("xiaomi_scale_4pro/assign", {
        mac: this._mac, target, log_ids: logIds, ...this._authPayload(),
      });
      this._toast(this.t("assignDone"));
      await this._loadEntries(true);
    } catch (err) {
      this._pinToken = null;
      this._updatePinState();
      this._toast(this._errText(err));
      await this._loadEntries(true);
    }
  }

  _openOpsModal() {
    if (!this._selected.size) {
      this._toast(this.t("noSelection"));
      return;
    }
    const root = this.shadowRoot;
    root.getElementById("opsAssignSelect").innerHTML = this._memberOptions("");
    root.getElementById("opsCount").textContent =
      `${this._selected.size} ${this.t("selected")}`;
    root.getElementById("opsModal").classList.add("open");
  }

  _closeOpsModal() {
    this.shadowRoot.getElementById("opsModal")?.classList.remove("open");
  }

  async _delete(logIds) {
    if (!logIds.length) return;
    if (!(await this._ensurePin(true))) return;
    if (!window.confirm(this.t("confirmDelete"))) return;
    try {
      const result = await this._call("xiaomi_scale_4pro/delete", {
        mac: this._mac, log_ids: logIds, ...this._authPayload(),
      });
      this._toast(`${result.deleted || 0} ${this.t("deleteDone")}`);
      logIds.forEach((id) => this._selected.delete(id));
      await this._loadEntries(true);
    } catch (err) {
      this._pinToken = null;
      this._updatePinState();
      this._toast(this._errText(err));
    }
  }

  _exportSelectedCsv() {
    const entries = this._entries.filter((e) => this._selected.has(e.log_id));
    if (!entries.length) {
      this._toast(this.t("noSelection"));
      return;
    }
    const columns = [
      ["log_id", "log_id"],
      ["time_iso", this.t("time")],
      ["weight", this.t("weight")],
      ["body_fat", this.t("bodyFat")],
      ["heart_rate", this.t("heartRate")],
      ["assigned_to", this.t("assignedTo")],
      ["assigned_name", this.t("assignedTo")],
      ["method", this.t("method")],
    ];
    const cell = (value) => {
      const text = value == null ? "" : String(value);
      return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
    };
    const lines = [
      columns.map(([, label]) => cell(label)).join(","),
      ...entries.map((e) => columns.map(([key]) => cell(e[key])).join(",")),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "xiaomi-scale-selected.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  _renderMemberSlotOptions(currentSlot) {
    const sel = this.shadowRoot.getElementById("memberSlot");
    if (!sel) return;
    let html = `<option value="0"${currentSlot === 0 ? " selected" : ""}>0 · ${esc(this.t("auto"))}</option>`;
    for (let slot = 1; slot <= 16; slot += 1) {
      const occ = this._occupiedBy(slot);
      const disabled = occ && occ.member_id !== this._editingMemberId;
      const label = occ ? `${slot} · ${esc(occ.name)}` : `${slot} · (${esc(this.t("available"))})`;
      html += `<option value="${slot}"${currentSlot === slot ? " selected" : ""} ${disabled ? "disabled" : ""}>${label}</option>`;
    }
    sel.innerHTML = html;
  }

  _openMemberModal() {
    this.shadowRoot.getElementById("memberModal")?.classList.add("open");
  }

  _closeMemberModal() {
    this.shadowRoot.getElementById("memberModal")?.classList.remove("open");
  }

  _resetMemberForm() {
    const root = this.shadowRoot;
    this._editingMemberId = null;
    root.getElementById("memberName").value = "";
    root.getElementById("memberHeight").value = "";
    root.getElementById("memberBirthdate").value = "";
    root.getElementById("memberSex").value = "male";
    root.getElementById("saveMemberBtn").textContent = this.t("addMember");
    root.getElementById("memberFormTitle").textContent = this.t("addMember");
    root.getElementById("cancelEditBtn").hidden = false;
    this._renderMemberSlotOptions(0);
    this._validateMemberForm();
  }

  _renderMembers() {
    const box = this.shadowRoot.getElementById("memberList");
    if (!box) return;
    const editing = this._members.find((m) => m.id === this._editingMemberId);
    this._renderMemberSlotOptions(editing ? editing.profile_id || 0 : 0);
    const addBtn = this.shadowRoot.getElementById("addMemberBtn");
    if (addBtn) addBtn.style.display = this._members.length >= 16 ? "none" : "";
    if (!this._members.length) {
      box.innerHTML = `<p>${esc(this.t("noData"))}</p>`;
      return;
    }
    box.innerHTML = `<table><thead><tr>
      <th data-i18n="name">${esc(this.t("name"))}</th><th>${esc(this.t("slot"))}</th>
      <th>${esc(this.t("heightCm"))}</th><th>${esc(this.t("sex"))}</th>
      <th>${esc(this.t("birthdate"))}</th><th>${esc(this.t("records"))}</th>
      <th></th><th></th><th></th></tr></thead><tbody>` + this._members.map((m) => `
      <tr>
        <td>${esc(m.name)}</td>
        <td>${m.profile_id ? m.profile_id : `0 · ${esc(this.t("auto"))}`}</td>
        <td>${m.height != null ? m.height : "—"}</td>
        <td>${esc(m.sex === "female" ? this.t("female") : this.t("male"))}</td>
        <td>${esc(m.birthdate || "—")}</td>
        <td>${m.records}</td>
        <td><span id="spark-${esc(m.id)}">—</span></td>
        <td><button class="secondary" data-edit-member="${esc(m.id)}">${esc(this.t("edit"))}</button></td>
        <td><button class="secondary" data-del-member="${esc(m.id)}">${esc(this.t("delete"))}</button></td>
      </tr>`).join("") + `</tbody></table>`;
    box.querySelectorAll("[data-edit-member]").forEach((el) => {
      el.addEventListener("click", () => this._editMember(el.getAttribute("data-edit-member")));
    });
    box.querySelectorAll("[data-del-member]").forEach((el) => {
      el.addEventListener("click", () => this._deleteMember(el.getAttribute("data-del-member")));
    });
    this._members.forEach((m) => this._fillSparkline(m));
  }

  async _fillSparkline(member) {
    const el = this.shadowRoot.getElementById(`spark-${member.id}`);
    if (!el) return;
    try {
      const data = await this._call("xiaomi_scale_4pro/logcat", {
        mac: this._mac, member: member.id, offset: 0, limit: 50,
      });
      const entries = (data.entries || []).filter((e) => e.weight != null).slice().reverse();
      if (entries.length < 2) return;
      const weights = entries.map((e) => Number(e.weight));
      const min = Math.min(...weights);
      const max = Math.max(...weights);
      const range = max - min || 1;
      const W = 120;
      const H = 28;
      const pts = entries
        .map((e, i) => `${((i / (entries.length - 1)) * W).toFixed(1)},${(H - 2 - ((weights[i] - min) / range) * (H - 4)).toFixed(1)}`)
        .join(" ");
      el.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><polyline fill="none" stroke="var(--primary-color,#03a9f4)" stroke-width="1.5" points="${pts}"/></svg>`;
    } catch (_) { /* trend sparkline is optional decoration */ }
  }

  _editMember(memberId) {
    const m = this._members.find((x) => x.id === memberId);
    if (!m) return;
    const root = this.shadowRoot;
    this._editingMemberId = memberId;
    root.getElementById("memberName").value = m.name || "";
    root.getElementById("memberHeight").value = m.height != null ? m.height : "";
    root.getElementById("memberBirthdate").value = m.birthdate || "";
    root.getElementById("memberSex").value = m.sex === "female" ? "female" : "male";
    root.getElementById("saveMemberBtn").textContent = this.t("save");
    root.getElementById("memberFormTitle").textContent = this.t("edit");
    root.getElementById("cancelEditBtn").hidden = false;
    this._renderMemberSlotOptions(m.profile_id || 0);
    this._validateMemberForm();
    this._openMemberModal();
  }

  async _saveMember() {
    const root = this.shadowRoot;
    const name = root.getElementById("memberName").value.trim();
    const height = Number(root.getElementById("memberHeight").value);
    const birthdate = root.getElementById("memberBirthdate").value;
    if (!this._validateMemberForm()) {
      this._toast(this.t("fillProfile"));
      return;
    }
    if (!(await this._ensurePin(false))) return;
    const payload = {
      mac: this._mac,
      name,
      height,
      sex: root.getElementById("memberSex").value,
      birthdate,
      profile_id: Number(root.getElementById("memberSlot").value || 0),
      ...this._authPayload(),
    };
    try {
      if (this._editingMemberId) {
        await this._call("xiaomi_scale_4pro/member_update", {
          ...payload, member_id: this._editingMemberId,
        });
      } else {
        await this._call("xiaomi_scale_4pro/member_create", payload);
      }
      this._toast(this.t("memberSaved"));
      this._closeMemberModal();
      this._resetMemberForm();
      await this._loadMembers();
      this._renderMembers();
      await this._loadEntries(true);
    } catch (err) {
      this._pinToken = null;
      this._updatePinState();
      this._toast(this._errText(err));
    }
  }

  async _deleteMember(memberId) {
    if (!(await this._ensurePin(true))) return;
    if (!window.confirm(this.t("confirmDeleteMember"))) return;
    try {
      await this._call("xiaomi_scale_4pro/member_delete", {
        mac: this._mac, member_id: memberId, ...this._authPayload(),
      });
      this._toast(this.t("memberDeleted"));
      if (this._editingMemberId === memberId) this._resetMemberForm();
      await this._loadMembers();
      this._renderMembers();
      await this._loadEntries(true);
    } catch (err) {
      this._pinToken = null;
      this._updatePinState();
      this._toast(this._errText(err));
    }
  }

  _renderMergeSources() {
    const box = this.shadowRoot.getElementById("mergeStep1");
    if (!box) return;
    box.innerHTML = `<h4>${esc(this.t("mergeStep1"))}</h4>` + this._members.map((m) => `
      <label><input type="checkbox" data-source="${esc(m.id)}" ${this._mergeSources.has(m.id) ? "checked" : ""}>
      ${esc(m.name)} <span style="opacity:.6">#${esc(String(m.id).slice(0, 4))} · ${m.records} ${esc(this.t("records"))}</span></label>`).join("");
    box.querySelectorAll("[data-source]").forEach((el) => {
      el.addEventListener("change", () => {
        const id = el.getAttribute("data-source");
        if (el.checked) this._mergeSources.add(id);
        else this._mergeSources.delete(id);
        // Changing the sources invalidates every later step's input.
        this._clearMergeAfter(1);
        this._updateMergeStepUi();
      });
    });
  }

  _occupiedBy(slot) {
    return this._slots.find((s) => s.slot === slot) || null;
  }

  _renderSlots() {
    const grid = this.shadowRoot.getElementById("slotGrid");
    let html = `<button class="slot secondary ${this._mergeSlot === 0 ? "selected" : ""}" data-slot="0">0 · ${esc(this.t("auto"))}</button>`;
    for (let slot = 1; slot <= 16; slot += 1) {
      const occ = this._occupiedBy(slot);
      const isSource = occ && this._mergeSources.has(occ.member_id);
      const disabled = occ && !isSource;
      const label = occ
        ? `${slot} · ${esc(occ.name)}${isSource ? ` (${esc(this.t("sourceSlot"))})` : ""}`
        : `${slot} · (${esc(this.t("available"))})`;
      html += `<button class="slot secondary ${this._mergeSlot === slot ? "selected" : ""}" data-slot="${slot}" ${disabled ? "disabled" : ""}>${label}</button>`;
    }
    grid.innerHTML = html;
    grid.querySelectorAll("[data-slot]").forEach((el) => {
      el.addEventListener("click", () => {
        this._mergeSlot = Number(el.getAttribute("data-slot"));
        this._renderSlots();
      });
    });
  }

  _updateMergeStepUi() {
    const root = this.shadowRoot;
    if (!root.getElementById("mergeStep1")) return;
    // All four steps stay visible; non-current steps are greyed out and
    // cannot be interacted with (navigation only via Back/Next below).
    for (let step = 1; step <= 4; step += 1) {
      root
        .getElementById(`mergeStep${step}`)
        .classList.toggle("step-inactive", step !== this._mergeStep);
    }
    root.getElementById("mergeBack").style.visibility = this._mergeStep > 1 ? "" : "hidden";
    const nextBtn = root.getElementById("mergeNext");
    nextBtn.textContent = this.t(this._mergeStep === 4 ? "execute" : "next");
    nextBtn.disabled =
      (this._mergeStep === 1 && this._mergeSources.size < 2) ||
      (this._mergeStep === 2 &&
        !Object.values(this._mergeProfileValid()).every(Boolean));
    if (this._mergeStep === 3) this._renderSlots();
    if (this._mergeStep === 4) this._renderMergeSummary();
  }

  _renderMergeSummary() {
    const root = this.shadowRoot;
    const name = root.getElementById("mergeName").value.trim();
    const parts = [...this._mergeSources].map((id) => {
      const m = this._members.find((x) => x.id === id);
      return m ? `${m.name} (${m.records} ${this.t("records")})` : id;
    });
    const slotLabel = this._mergeSlot === 0 ? `0 · ${this.t("auto")}` : `${this.t("slot")} ${this._mergeSlot}`;
    root.getElementById("mergeSummary").textContent =
      `${parts.join(" + ")} ${this.t("into")} ${name || "?"} · ${slotLabel}`;
  }

  async _mergeNext() {
    const root = this.shadowRoot;
    if (this._mergeStep === 1) {
      if (this._mergeSources.size < 2) { this._toast(this.t("chooseSources")); return; }
      this._mergeStep = 2;
    } else if (this._mergeStep === 2) {
      if (!this._validateMergeForm()) {
        this._toast(this.t("fillProfile"));
        return;
      }
      this._mergeStep = 3;
    } else if (this._mergeStep === 3) {
      this._mergeStep = 4;
    } else {
      await this._executeMerge();
      return;
    }
    this._updateMergeStepUi();
  }

  async _executeMerge() {
    if (!(await this._ensurePin(true))) return;
    if (!window.confirm(this.t("confirmMerge"))) return;
    const root = this.shadowRoot;
    try {
      await this._call("xiaomi_scale_4pro/merge", {
        mac: this._mac,
        sources: [...this._mergeSources],
        name: root.getElementById("mergeName").value.trim(),
        height: Number(root.getElementById("mergeHeight").value),
        sex: root.getElementById("mergeSex").value,
        birthdate: root.getElementById("mergeBirthdate").value,
        profile_id: this._mergeSlot,
        delete_sources: true,
        ...this._authPayload(),
      });
      this._toast(this.t("mergeDone"));
      this._resetMergeState();
      this._showView("data");
      await this._reloadAll();
    } catch (err) {
      this._pinToken = null;
      this._updatePinState();
      this._toast(this._errText(err));
    }
  }
}

if (!customElements.get("xiaomi-scale-4pro-panel")) {
  customElements.define("xiaomi-scale-4pro-panel", XiaomiScalePanel);
}
