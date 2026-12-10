import {datatable_reload_table, datatable_row_data_from_id, datatables_init} from "../datatables/dt.js";
import {fetch_delete, fetch_get, fetch_update} from "../common/common.js";

const meta = await fetch_get("document.meta");

const __document_delete = async (ids) => {
    bootbox.confirm("Wilt u dit/deze document(en) verwijderen?", async result => {
        if (result) {
            await fetch_delete("document.document", {ids})
            datatable_reload_table();
        }
    });
}

const __document_export = async (ids) => {
    bootbox.confirm("Wilt u dit/deze document(en) exporteren?<br>Opgelet, meerdere documenten worden samengevoegd tot één pdf", async result => {
        if (result) {
            window.open(Flask.url_for("document.export", {ids}), "_blank");
        }
    });
}

const __change_document_type = async ids => {
    const doc = ids.length === 1 && ids[0] ? datatable_row_data_from_id(ids[0]) : null;
    if (!doc) {
        await Swal.fire({icon: "warning", text: "Selecteer één attest om de soort te wijzigen."});
        return;
    }

    const result = await Swal.fire({
        title: "Attestsoort wijzigen",
        input: "select",
        inputOptions: meta.document_type_labels,
        inputValue: doc.document_type,
        showCancelButton: true,
        confirmButtonText: "Opslaan",
        cancelButtonText: "Annuleren",
    });
    if (result.isConfirmed && result.value && result.value !== doc.document_type) {
        const response = await fetch_update("document.document", {id: doc.DT_RowId, document_type: result.value});
        if (response?.document) datatable_reload_table();
    }
};

const context_menu_items = [
    {type: "item", label: "Attestsoort wijzigen", iconscout: "edit", level: 3, cb: __change_document_type},
    {type: "divider"},
    {type: "item", label: 'Document(en) exporteren', iconscout: 'export', cb: __document_export},
    {type: "divider"},
    {type: "item", label: 'Document(en) verwijderen', iconscout: 'trash-alt', cb: __document_delete},
]

const filter_menu_items = [
    {
        type: 'select',
        id: 'school-select',
        label: 'Deelschool',
        options: [{value: "all", label: "Alle"}].concat(meta.schools.map(s => ({value: s, label: s.toUpperCase()}))),
        default: 'all',
        persistent: true
    },
    {
        type: 'checkbox',
        id: 'processed-check',
        label: 'Afgehandeld?',
        options: [{value: false, label: "Neen"}, {value: true, label: "Ja"}],
        default: false,
        persistent: true
    }
]

const cell_edit = (id, column, value) => {
    if (column === "processed") datatable_reload_table();
}

$(document).ready(async function () {
    datatables_init({filter_menu_items, context_menu_items, callbacks: {cell_edit}});
});
