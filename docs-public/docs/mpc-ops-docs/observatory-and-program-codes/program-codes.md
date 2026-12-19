# Program Codes

The Minor Planet Center assigns program codes to identify different observers using the same telescope. These codes distinguish between multiple observation programs at individual facilities.

## Downloadable table
Lists of assigned program codes are accessible in multiple formats:

1. The [Program Codes API](../apis/program-codes.md), which returns program codes in JSON format.
2. The [Explorer's list](https://data.minorplanetcenter.net/explorer/?tab=Lists&list=Program+Codes), which also offers a JSON download option.
3. This [plain text](https://minorplanetcenter.net/iau/lists/ProgramCodes.txt) format.
<!-- Note: this last file is on mpcweb1:/base/public/static/downloadable-files 
which is also the one in /var/www/django/program_codes.json -->

See the [Assigned Program Codes](#assigned-program-codes) section below for a description of the table's contents.

## How to obtain a program code 

### New observatory codes
The MPC assigns a program code to each new observatory code by default.
The MPC holds your first submission until an MPC staff member validates the observations. Once validated, those observations are processed automatically.

### Whatcode directory
If you haven't been assigned a program code or if the MPC believes that your observations have not reached the desired quality, your observations are held in the `whatcode` directory. If you believe this was done by mistake, please let us know. If you don't have a program code yet, and you are submitting observations from publicly available archives, then you need to [follow these instructions](../archival-submissions/how-to-submit-archival-observations.md). In all the other cases, please [contact the MPC Helpdesk](https://mpc-service.atlassian.net/servicedesk/customer/portals).

### Archival observations
Please [follow these instructions](../archival-submissions/how-to-submit-archival-observations.md) if you need to report observations from publicly available archives and you do not have a verified program code.

## Assigned Program Codes
The table contains:

- **Observatory Code**: The MPC's designation for each observatory
- **Double character program code**: Base-62 conversion of the progressive number and program code used in the [ADES](https://github.com/IAU-ADES/ADES-Master) format and in the PostgreSQL `obs_sbn` table under the `prog` field. 
- **Single character program code**: Single-character identifier assigned by the MPC to each observer. The single character is used in the MPC-1992 legacy format.
- **Contact Name**: The primary observer's name.
- **Additional Coinvestigators**: Collaborating researchers share the same program code.

!!! note
    The MPC1992 80-column format and ADES format differ in their program code representation. In [ADES](https://github.com/IAU-ADES/ADES-Master) and the `obs_sbn` table, the `prog` field uses base-62 encoding of the progressive number assigned to each program code. Single-character representations exist for codes up to progressive number 93. Beyond that threshold, no single-character representation exists, so the program code field remains blank in the 80-column format.
