let totalProjectUnits = 0;
let latestRatePerSqft = 0;
let latestOwnerRevenue = 0;
let latestBuilderRevenue = 0;
let latestOwnerTax = 0;
let latestBuilderTax = 0;

async function checkCompliance() {

    const data = {
        road_width: document.getElementById("road_width").value,
        plot_size: document.getElementById("plot_size").value,
        total_units: document.getElementById("total_units").value
    };
    
    const response = await fetch("/check", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(data)
    });

    const result = await response.json();

    renderComplianceUI(result);

    if (result.final_status === "CMDA Eligible") {

        approvedMaxFloors = (result.cmda_details.max_floors_allowed !== undefined && result.cmda_details.max_floors_allowed !== null)
            ? Number(result.cmda_details.max_floors_allowed)
            : null;

        totalProjectUnits = Number(document.getElementById("total_units").value);
        
        document.getElementById("ownerSection").style.display = "block";
    }
    console.log("CMDA RESPONSE:", result.cmda_details);
    console.log("Approved Floors:", approvedMaxFloors);
}

function renderComplianceUI(result) {

    const container = document.getElementById("complianceResult");

    if (result.final_status !== "CMDA Eligible") {

        container.innerHTML = `
            <div class="result-title rejected">
                ❌ Construction Rejected
            </div>
            <div class="result-row">
                Reason: ${result.reason}
            </div>
        `;
        return;
    }

    const cmda = result.cmda_details;
    const rera = result.rera_details;

    container.innerHTML = `
        <div class="result-title approved">
            ✅ CMDA Approved
        </div>

        <div class="result-row">
            🏢 Building Type Allowed:
            <b>${cmda.building_type_allowed}</b>
        </div>

        <div class="result-row">
            🏗 Maximum Floors:
            <b>${cmda.max_floors ?? "High-Rise (No Limit)"}</b>
        </div>

        <div class="result-title" style="margin-top:15px;">
            📋 RERA Compliance
        </div>

        <div class="result-row">
            Registration Required:
            <b>${rera.rera_required ? "Yes" : "No"}</b>
        </div>

        <div class="result-row">
            70% Escrow Rule:
            <b>${rera.escrow_70_percent_rule ? "Applicable" : "Not Required"}</b>
        </div>
    `;
}

let approvedMaxFloors = null;
let pieChartInstance = null;
let profitChartInstance = null;
let ownerShare = 0;
let builderShare = 0;
let projectTypeSelected = "";

async function fetchAreaRate() {

    const area = document.getElementById("area").value;

    const response = await fetch("/get-area-rate", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ area})
    });

    const data = await response.json();
    return Number(data.rate) || 0;
}

function generateShareChart() {

    const ownerFloorsInput =
        document.getElementById("owner_floors").value;

    const ownerFloors = Number(ownerFloorsInput);

    projectTypeSelected =
        document.getElementById("project_type").value;

    /* ---------- INPUT VALIDATION ---------- */

    if (!ownerFloors || ownerFloors <= 0) {
        alert("Enter valid floor count.");
        return;
    }

    if (
        approvedMaxFloors !== null &&
        ownerFloors > approvedMaxFloors
    ) {
        alert("Selected floors exceed CMDA approval!");
        return;
    }

    /* ---------- SHARE CALCULATION ---------- */

    ownerShare = ownerFloors;

    // Total Units drives project capacity
    builderShare = Math.max(totalProjectUnits - ownerShare, 0);

    console.log("Owner:", ownerShare,
                "Builder:", builderShare);

    /* ---------- DESTROY OLD CHART (IMPORTANT) ---------- */

    if (pieChartInstance) {
        pieChartInstance.destroy();
        pieChartInstance = null;
    }
    if (ownerFloors > totalProjectUnits) {
    alert("Owner share cannot exceed total units.");
    return;
}
    /* ---------- CREATE NEW PIE ---------- */

    const ctx =
        document.getElementById("pieChart").getContext("2d");

    pieChartInstance = new Chart(ctx, {
        type: "pie",
        data: {
            labels: ["Owner Floors", "Builder Floors"],
            datasets: [{
                data: [ownerShare, builderShare]
            }]
        },
        options: {
            responsive: false,
            animation: {
                animateRotate: true
            }
        }
    });

    /* ---------- NEXT STEP ---------- */

    document.getElementById("locationSection").style.display = "block";
    const scc = document.getElementById("shareChartCard");
    if (scc) scc.style.display = "block";

    document.getElementById("summary").innerHTML = `
        <h4>Share Model Created</h4>
        Approved Floors:
        ${approvedMaxFloors === null
            ? "High-Rise (Unlimited)"
            : approvedMaxFloors}
        <br>
        Owner Floors: ${ownerShare}<br>
        Builder Floors: ${builderShare}<br>
        Mode: ${projectTypeSelected}<br><br>
        👉 Enter location to generate revenue model.
    `;
}

async function generateRevenueModel() {

    const area = document.getElementById("area").value.trim();

    if (!area) {
        alert("Please enter Area.");
        return;
    }

    document.getElementById("summary").innerHTML =
        "⏳ Fetching latest market rate...";

    const ratePerSqft = await fetchAreaRate();
    latestRatePerSqft = ratePerSqft;
    const sqftPerFloor = 1500;
    const revenuePerFloor = ratePerSqft * sqftPerFloor;

    const ownerRevenue =
        Math.max(ownerShare, 0) * revenuePerFloor;

    const builderRevenue =
        Math.max(builderShare, 0) * revenuePerFloor;

    latestOwnerRevenue = ownerRevenue;
    latestBuilderRevenue = builderRevenue;
    /* ---------- PROFIT CHART ---------- */

    if (profitChartInstance) {
        profitChartInstance.destroy();
    }

    const ctx = document.getElementById("profitChart").getContext("2d");
    ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);

    profitChartInstance = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: ['Owner', 'Builder'],
            datasets: [{
                label: 'Estimated Revenue (₹)',
                data: [ownerRevenue, builderRevenue]
            }]
        }
    });

    /* ---------- TAX ENGINE ---------- */

    const taxResponse = await fetch("/tax-compliance", {
        method: "POST",
        headers: {"Content-Type":"application/json"},
        body: JSON.stringify({
            owner_revenue: ownerRevenue,
            builder_revenue: builderRevenue
        })
    });

    const tax = await taxResponse.json();

    latestOwnerTax =
    tax.owner.Tax_Payable.Income_Tax +
    tax.owner.Tax_Payable.GST.net_gst_payable;

    latestBuilderTax =
    tax.builder.Tax_Payable.Income_Tax +
    tax.builder.Tax_Payable.GST.net_gst_payable;

    /* ---------- FINAL OUTPUT ---------- */
    if (typeof window._renderSummary === 'function') {
        window._renderSummary(area, ratePerSqft, ownerRevenue, builderRevenue, tax);
    } else {
        document.getElementById("summary").innerHTML = `
            <h4>Revenue Projection</h4>
            Location: ${area}<br>
            Market Rate: ₹ ${Math.round(ratePerSqft).toLocaleString()} / sqft<br><br>

            <b>Estimated Revenue</b><br>
            Owner: ₹ ${Math.round(ownerRevenue).toLocaleString()}<br>
            Builder: ₹ ${Math.round(builderRevenue).toLocaleString()}
            <hr>
            <h3>Tax Projection</h3>
            <b>Owner</b><br>
            Income Tax: ₹ ${Math.round(tax.owner.Tax_Payable.Income_Tax).toLocaleString()}<br>
            GST: ₹ ${Math.round(tax.owner.Tax_Payable.GST.net_gst_payable).toLocaleString()}<br><br>
            <b>Builder</b><br>
            Income Tax: ₹ ${Math.round(tax.builder.Tax_Payable.Income_Tax).toLocaleString()}<br>
            GST: ₹ ${Math.round(tax.builder.Tax_Payable.GST.net_gst_payable).toLocaleString()}
        `;
    }
}

function goToNextPage() {
    window.location.href = "/dashboard";  // create this route
}

let formsOpened = { landowner: false, builder: false };

function handleFormSubmission(type) {
    formsOpened[type] = true;
    
    // Visually update the clicked button
    const btn = document.getElementById('btn-' + type);
    if (btn) {
        btn.style.backgroundColor = '#28a745';
        if (!btn.innerText.includes('✓')) {
            btn.innerText += ' ✓';
        }
    }

    const waitMsg = document.getElementById('form-wait-msg');
    
    if (formsOpened.landowner && formsOpened.builder) {
        if (waitMsg) {
            waitMsg.innerText = "Both forms opened! Redirecting to verification...";
            waitMsg.style.display = 'block';
        }
        setTimeout(() => {
            window.location.href = "/email-verification";
        }, 1500);
    } else {
        if (waitMsg) {
            waitMsg.style.display = 'block';
        }
    }
}

let ownerValid = false;
let builderValid = false;

function checkBothVerified() {

    const ownerText =
        document.getElementById("ownerStatus").innerText;

    const builderText =
        document.getElementById("builderStatus").innerText;

    ownerValid = ownerText.includes("Verified");
    builderValid = builderText.includes("Verified");

    if (ownerValid && builderValid) {
        document.getElementById("continueSection")
            .style.display = "block";
    }
}
async function verifyEmail(type) {

    let emailInput =
        type === "owner"
        ? document.getElementById("ownerEmail")
        : document.getElementById("builderEmail");

    let statusDiv =
        type === "owner"
        ? document.getElementById("ownerStatus")
        : document.getElementById("builderStatus");

    const email = emailInput.value.trim();

    if (!email) {
        statusDiv.innerHTML = "❌ Please enter email";
        statusDiv.style.color = "red";
        return;
    }

    // Show spinner
    statusDiv.innerHTML =
        `<span class="spinner"></span> Verifying...`;
    statusDiv.style.color = "black";

    const endpoint =
        type === "owner"
        ? "/verify-owner"
        : "/verify-builder";

    try {
        const response = await fetch(endpoint, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({ email })
        });

        if (!response.ok) {
            throw new Error("Server error");
        }

        const result = await response.json();

        if (!result.valid) {
            statusDiv.innerHTML = "❌ Invalid Email";
            statusDiv.style.color = "red";
            return;
        }

        statusDiv.innerHTML = "✅ Email Verified";
        statusDiv.style.color = "green";

        checkBothVerified();

    } catch (error) {
        statusDiv.innerHTML = "❌ Verification Failed";
        statusDiv.style.color = "red";
        console.error(error);
    }
}
function collectProjectData() {

    const data = {

        /* -------- COMPLIANCE INPUTS -------- */
        road_width: Number(
            document.getElementById("road_width")?.value || 0
        ),

        plot_size: Number(
            document.getElementById("plot_size")?.value || 0
        ),

        total_units: Number(
            document.getElementById("total_units")?.value || 0
        ),

        /* -------- SHARE MODEL -------- */
        owner_floors: Number(
            document.getElementById("owner_floors")?.value || 0
        ),

        approved_max_floors: approvedMaxFloors,

        owner_share_units: ownerShare,
        builder_share_units: builderShare,

        project_type:
            document.getElementById("project_type")?.value || "",

        /* -------- LOCATION -------- */
        area:
            document.getElementById("area")?.value || "",

        /* -------- MARKET DATA -------- */
        market_rate_per_sqft: latestRatePerSqft,

        /* -------- REVENUE PROJECTION -------- */
        revenue_projection: {
            owner_revenue: latestOwnerRevenue,
            builder_revenue: latestBuilderRevenue
        },

        /* -------- TAX PROJECTION -------- */
        tax_projection: {
            owner_tax_payable: latestOwnerTax,
            builder_tax_payable: latestBuilderTax
        },

        /* -------- META -------- */
        generated_at: new Date().toISOString()
    };

    return data;
}

window.addEventListener("DOMContentLoaded", async function() {

    try {
        const response = await fetch("/get-localities");
        const localities = await response.json();

        const dataList = document.getElementById("localityList");

        localities.forEach(locality => {
            const option = document.createElement("option");
            option.value = locality;
            dataList.appendChild(option);
        });

    } catch (error) {
        console.error("Failed to load localities:", error);
    }

});

window.addEventListener("DOMContentLoaded", function() {

    const ownerInput = document.getElementById("ownerEmail");
    const builderInput = document.getElementById("builderEmail");

    if (ownerInput) {
        ownerInput.addEventListener("keydown", function(e) {
            if (e.key === "Enter") {
                verifyEmail("owner");
            }
        });
    }

    if (builderInput) {
        builderInput.addEventListener("keydown", function(e) {
            if (e.key === "Enter") {
                verifyEmail("builder");
            }
        });
    }

});