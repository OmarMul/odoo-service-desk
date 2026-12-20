import { Component, onWillStart, proxy, usePlugin } from "@odoo/owl";
import { ORM } from "@web/core/orm_plugin";
import { registry } from "@web/core/registry";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";


export class ServiceDeskDashboard extends Component {
    static template = "service_desk.Dashboard";

    orm = usePlugin(ORM)
    action = usePlugin(ActionPlugin)

    state = proxy({
        loading: true,
        error: null,
        data: {
            now: false,
            open_count: 0,
            overdue_count: 0,
            unassigned_count: 0,
            done_count: 0,
            per_technician: [],
        },
    });

    setup() {
        onWillStart(async () => {
            await this.loadData()
        });
    }

    async loadData() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call(
                "service.desk.ticket",
                "get_dashboard_data",
                []
            );
            this.state.data = data;
        } catch (err) {
            this.state.error = err?.message || "Failed to load dashboard data.";
        } finally {
            this.state.loading = false;
        }
    }

    openTickets(title, domain) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: title,
            res_model: "service.desk.ticket",
            views: [
                [false, "list"],
                [false, "kanban"],
                [false, "form"],
            ],
            domain,
        });
    }

    openOpenTickets() {
        this.openTickets("Open Tickets", [
            ["state", "not in", ["done", "cancelled"]],
        ]);
    }

    openOverdueTickets() {
        const domain = [
            ["state", "not in", ["done", "cancelled"]],
            ["deadline", "!=", false],
        ];
        if (this.state.data.now) {
            domain.push(["deadline", "<", this.state.data.now]);
        }
        this.openTickets("Overdue Tickets", domain);
    }

    openUnassignedTickets() {
        this.openTickets("Unassigned Tickets", [
            ["state", "not in", ["done", "cancelled"]],
            ["technician_id", "=", false],
        ]);
    }

    openDoneTickets() {
        this.openTickets("Completed Tickets", [["state", "=", "done"]]);
    }

    openTechnicianTickets(tech) {
        this.openTickets(`Open Tickets — ${tech.name}`, [
            ["state", "not in", ["done", "cancelled"]],
            ["technician_id", "=", tech.id],
        ]);
    }

    openTechnicianOverdue(tech) {
        const domain = [
            ["state", "not in", ["done", "cancelled"]],
            ["technician_id", "=", tech.id],
            ["deadline", "!=", false],
        ];
        if (this.state.data.now) {
            domain.push(["deadline", "<", this.state.data.now]);
        }
        this.openTickets(`Overdue Tickets — ${tech.name}`, domain);
    }
}

registry.category("actions").add("service_desk.dashboard", ServiceDeskDashboard);