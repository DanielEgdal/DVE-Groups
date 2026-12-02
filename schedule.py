from collections import defaultdict
from math import ceil
from markupsafe import escape
from pandas import Timestamp

import pytz

## Remove the old way of handling combined events, handle combined events better

class Schedule():
    def __init__(self,stations,stages):
        self.name = ''
        self.longName= ''
        self.timezone = ''
        self.amountStations = stations
        self.amountStages = stages
        self.events = [] # list of lists. Inner lists have three values: Event name, s time, and e time of r1.
        self.eventWOTimes = []
        self.timelimits = {}
        self.eventTimes = {} # event -> touple of start and end time
        self.eventCompetitors = defaultdict(list)
        self.daySplit = [0] # the index where a day changes. Len = days-1
        self.groups = {} # event -> groupnum -> group
        self.subSeqAmountCompetitors = {} # event+roundnumber -> amount of competitors
        self.subSeqGroupCount = {} # event+roundnumber -> number of groups
        self.stationOveriew = {}
        self.judgeStationOveriew = {}
        self.groupJudges = {} # event -> groupnum -> group. Made later
        self.groupRunners = {} # Will be event -> groupnum -> group. Made later
        self.groupScramblers = {} # Will be event -> groupnum -> group. Made later
        self.inVenue = defaultdict(set) # event -> set of people in venue
        self.unpred = set() # I didn't use this, but was planning on using it to account for some people not being present for all individual attempts for certain events. 
        self.overlappingEvents = defaultdict(list) # Event -> list of events happening during the timespan of it.
        self.groupTimes = {} # event -> groupnum -> tuple(timeS,timeE)
        self.subSeqGroupTimes = {} # event+roundnum -> groupnum -> tuple(timeS,timeE)
        self.organizers = None # List of organizers and delegates
        self.delegates = None # List of delegates
        self.participationSources = {} # round ID -> participation source
        self.registrationCounts = {}
        self.dualEvents = set()
        self.entire = []
        self.mbldCounter = 0
        self.sideStageEvents = set()
        self.maxAmountGroups = 0
        self.childActivityMapping = {} # Event -> group -> ID
        self.combinedEvents = None
        self.allCombinedEvents = [] # List of list contaning events held together.
        self.setOfCombinedEvents = set()

    def extractSetOfCombinedEvents(self):
        for listOfEvents in self.allCombinedEvents:
            for event in listOfEvents:
                self.setOfCombinedEvents.add(event)
        
    def order(self): # ordering events in schedule
        self.events.sort(key=lambda x:x[1]) 
    
    def order_entire(self):
        self.entire.sort(key=lambda x:x[1])

    def orderCompetitors(self,personInfo,combinedEvents): # For scrambling
        for event in self.eventCompetitors:
            if event == combinedEvents:
                for person in personInfo:
                    comSplit = event.split('-')
                    personInfo[person].prs[combinedEvents] = personInfo[person].prs[comSplit[0]] + personInfo[person].prs[comSplit[1]]
            self.eventCompetitors[event].sort(key=lambda x:personInfo[x].prs[event]*personInfo[x].orga)

    def getIndividualGroupTimes(self):
        for event in self.groups:
            self.groupTimes[event] = {}
            amountOfGroups = len(self.groups[event])
            diff = self.eventTimes[event][1] - self.eventTimes[event][0]
            perGroup = diff/amountOfGroups
            for groupNum in self.groups[event]:
                self.groupTimes[event][groupNum] = ((self.eventTimes[event][0]+ (perGroup*(groupNum-1))).round(freq='s'),(self.eventTimes[event][0]+ (perGroup*(groupNum))).round(freq='s'))
                # self.groupTimes[event][groupNum] = ("tid 1", "tid 2")

    def getSubSeqGroupTimes(self):
        for event in self.subSeqGroupCount:
            self.subSeqGroupTimes[event] = {}
            diff = self.eventTimes[event][1] - self.eventTimes[event][0]
            perGroup = diff/self.subSeqGroupCount[event]
            for groupNum in range(1,self.subSeqGroupCount[event]+1):
                self.subSeqGroupTimes[event][groupNum] = ((self.eventTimes[event][0]+ (perGroup*(groupNum-1))).round(freq='S'),(self.eventTimes[event][0]+ (perGroup*(groupNum))).round(freq='S'))


    def getDaySplit(self):
        for i in range(1,len(self.events)):
            if self.events[i][1].day == self.events[i-1][1].day:
                pass
            else:
                self.daySplit.append(i)

    def eventTimeChecker(self, event1,event2): # There might be more erros with equal end times, just fixed the last one
        if (event1[2] > event2[1] and event1[2] < event2[2]) or (event1[1] > event2[1] and event1[1] < event2[2]) or (event1[2] > event2[2] and event1[1] < event2[2]) or (event1[1] < event2[1] and event2[2] <= event1[2]):
            return True
        else:
            return False
    # if I weren't lazy this should be the same function
    def groupTimeChecker(self, event1,event2): # Group1 and group2
        if (event1[1] > event2[0] and event1[1] < event2[1]) or (event1[0] > event2[0] and event1[0] < event2[1]) or (event1[1] > event2[1] and event1[0] < event2[1]) or (event1[0] < event2[0] and event2[1] <= event1[1]):
            return True
        else:
            return False

    def identifyOverlap(self): # Which events overlap
        for idx, event in enumerate(self.events):
            for event2 in self.events[idx+1:]:
                if self.eventTimeChecker(event,event2):
                    self.overlappingEvents[event[0]].append(event2[0])
                    self.overlappingEvents[event2[0]].append(event[0])

def getAvailableDuring(personInfo,scheduleInfo,combinedEvents=None):
    """
    Identify during which events people should be present based on their registration. 
    People are considered to be available for an event if they compete in it, or if they are competing on that day
    and have a registration for an event before and after the event.
    """
    if combinedEvents==None:
        combinedEvents = ('k','k')
        combinedEvents1 = ('k-k')
    else:
        combinedEvents1 = combinedEvents[0]+'-'+combinedEvents[1]
    for person in personInfo:
        for idj, days in enumerate(scheduleInfo.daySplit):
            min = 18
            max = 0
            if idj != len(scheduleInfo.daySplit)-1:
                to = scheduleInfo.daySplit[idj+1]
            else:
                to = len(scheduleInfo.events)
            for idx,event in enumerate(scheduleInfo.events[days:to]):
                if event[0] in personInfo[person].events:
                    if idx < min:
                        min = idx
                    if idx > max:
                        max = idx
                elif event[0] == combinedEvents1:
                    for comSplit in combinedEvents:
                        if comSplit in personInfo[person].events:
                            if idx < min:
                                min = idx
                            if idx > max:
                                max = idx
            for event in scheduleInfo.events[days+min:days+max+1]:
                personInfo[person].availableDuring.add(event[0])
                scheduleInfo.inVenue[event[0]].add(person)

def combineEvents(event1,event2): # Pretty stupid function. The combined events is used super inconsistently
    return (event1,event2)

def combineCompetitors(scheduleInfo:Schedule, setOfEvents):
    competitorsInSet = [] # Technically this logic is duplicated.
    for event in setOfEvents:
        competitorsInSet = list(set(scheduleInfo.eventCompetitors[event]) | set(competitorsInSet))
    return competitorsInSet

def createDictRound(scheduleInfo:Schedule,event):
    scheduleInfo.groupJudges[event] = {}
    scheduleInfo.groups[event] = {}
    scheduleInfo.stationOveriew[event] = {}
    scheduleInfo.groupScramblers[event] = {}
    scheduleInfo.groupRunners[event] = {}
    
def createDictGroup(scheduleInfo:Schedule,event,group):
    scheduleInfo.groupJudges[event][group] = []
    scheduleInfo.groups[event][group] = []
    scheduleInfo.stationOveriew[event][group] = {}
    scheduleInfo.groupScramblers[event][group] = []
    scheduleInfo.groupRunners[event][group] = []

def getGroupCount(scheduleInfo:Schedule,fixedSeating,stationCount,custom=[False],just1=[False]):
    """
    The script isn't made for specifying a different amount of stations per event.
    Use the 'custom' variable to specify the exact amount of groups you want if there is something extraordinary
    'just1' is when you only want one group of the event.
    """
    if type(custom) == dict: # dictionary
        for event in custom:
            createDictRound(scheduleInfo,event)
            for amount in range(1,custom[event]+1):
                createDictGroup(scheduleInfo,event,amount)
    if just1[0]:
        for event in just1:
            if (event in scheduleInfo.eventWOTimes) and (event not in custom) and (event not in scheduleInfo.setOfCombinedEvents):
                createDictRound(scheduleInfo,event)
                createDictGroup(scheduleInfo,event,1)
    if fixedSeating:
        for event in scheduleInfo.eventCompetitors:
            if (event not in just1) and (event not in custom) and (event not in scheduleInfo.setOfCombinedEvents):
                createDictRound(scheduleInfo,event)
                for amount in range(1,max([ceil(len(scheduleInfo.eventCompetitors[event])/stationCount) +1,3])):
                    createDictGroup(scheduleInfo,event,amount)
    else:
        # stationCount *=1.15
        for event in scheduleInfo.eventCompetitors:
            if (event not in just1) and (event not in custom) and (event not in scheduleInfo.setOfCombinedEvents):
                createDictRound(scheduleInfo,event)
                for amount in range(1,max([ceil(len(scheduleInfo.eventCompetitors[event])/stationCount) +1,3])):
                    createDictGroup(scheduleInfo,event,amount)
    
    if scheduleInfo.allCombinedEvents:
        for setOfEvents in scheduleInfo.allCombinedEvents:
            competitorsInSet = combineCompetitors(scheduleInfo,setOfEvents)
            for event in setOfEvents:
                createDictRound(scheduleInfo,event)
                for amount in range(1,max([ceil(len(competitorsInSet)/stationCount) +1,3])):
                        createDictGroup(scheduleInfo,event,amount)

def advancementCalculation(Type,level,competitorCount,event,text_log):
    if Type == "percent":
        return int((level/100) * competitorCount)
    elif Type == "ranking":
        return level
    elif Type == "resultAchieved":
        text_log.write(f'Dont know how many will get under X for {event[0]}, setting 75% \n')
        return int(competitorCount * 0.75)
    else:
        raise NotImplementedError("got a non existing advancement type")

def convertCompetitorCountToGroups(count,stations,event,text_log):
    expectedGroupNumber = ceil(count/stations)
    if expectedGroupNumber < 2:
        text_log.write(f"just one group for a subseq rounds, check if this inteded. Manually bumping to 2 {event[0]} \n")
        expectedGroupNumber+=1
    return expectedGroupNumber

def getSubSeqGroupCount(fixedCompetitors,scheduleInfo,text_log):
    if fixedCompetitors:
        counts = {}
        pending = set()

        def competitorCount(round_id):
            if round_id in counts:
                return counts[round_id]
            if round_id in pending:
                raise ValueError(f"Circular participation source for {round_id}")
            if round_id not in scheduleInfo.participationSources:
                raise ValueError(f"Unknown participation source round: {round_id}")
            pending.add(round_id)
            source = scheduleInfo.participationSources[round_id]
            if source['type'] == 'registrations':
                count = scheduleInfo.registrationCounts[round_id.split('-')[0]]
            elif source['type'] in ('round','linkedRounds'):
                round_ids = [source['roundId']] if source['type'] == 'round' else source['roundIds']
                if not round_ids:
                    raise ValueError(f"Empty participation source for {round_id}")
                if source['type'] == 'linkedRounds':
                    # Linked rounds share entrants; summing their counts would count people twice.
                    linked_sources = [scheduleInfo.participationSources[rid] for rid in round_ids]
                    if any(linked != linked_sources[0] for linked in linked_sources[1:]):
                        raise NotImplementedError(f"Linked rounds with different participation sources: {round_id}")
                eligible = competitorCount(round_ids[0])
                condition = source['resultCondition']
                count = advancementCalculation(condition['type'],int(condition['value']),eligible,(round_id,),text_log)
            else:
                raise NotImplementedError(f"Unsupported participation source for {round_id}: {source['type']}")
            pending.remove(round_id)
            counts[round_id] = count
            return count

        for event in scheduleInfo.entire:
            if event[0][-1] in ('2','3','4'):
                proceeding = competitorCount(f"{event[0][:-1]}-r{event[0][-1]}")
                scheduleInfo.subSeqAmountCompetitors[event[0]] = proceeding
                if event[0][-1] == '2' and event[0][:-1] in scheduleInfo.dualEvents:
                    group_event = "-".join(scheduleInfo.combinedEvents) if event[0][:-1] in scheduleInfo.combinedEvents else event[0][:-1]
                    scheduleInfo.subSeqGroupCount[event[0]] = len(scheduleInfo.groups[group_event])
                else:
                    scheduleInfo.subSeqGroupCount[event[0]] = convertCompetitorCountToGroups(proceeding,scheduleInfo.amountStations, event,text_log)
    else: # Waiting area
        raise NotImplementedError

def scheduleBasicInfo(data,personInfo,organizers,delegates,stations,stages,fixed,text_log,customGroups=[False], combinedEvents=None,allCombinedEvents=[[]],just1GroupofBigBLD=True) -> Schedule: # Custom groups is a dict, combined evnets is touple
    """
    Get all the basic information for the schedule. 
    Doesn't store which stage events appear on, but will look into if events overlap (but not fully)
    """
    
    if combinedEvents==None:
        combinedEvents = ('k','k')
    schedule = Schedule(stations,stages)
    
    schedule.combinedEvents = combinedEvents
    # schedule.amountStations = stations
    schedule.name = data['id']
    schedule.longName = data['name']
    schedule.registrationCounts = {
        event['id']: sum(event['id'] in person.events for person in personInfo.values())
        for event in data['events']
    }
    already_there = set()
    timezone = pytz.timezone(data["schedule"]["venues"][0]["timezone"])
    tempFm = [] # not used for its purpose in the end
    tempMb = [] # not used for its purpose in the end
    for id_room, room in enumerate(data["schedule"]["venues"][0]['rooms']): # Assumes room one is the main stage
        for val in room["activities"]:
            starttime = Timestamp(val['startTime'][:-1]).tz_localize(pytz.utc).tz_convert(timezone)
            endtime = Timestamp(val['endTime'][:-1]).tz_localize(pytz.utc).tz_convert(timezone)
            if val['activityCode'][0] != 'o':
                if len(val['activityCode']) < 9:
                    if val['activityCode'][-1] not in ['3','2','4'] and val['activityCode'][:-3] not in already_there:
                        tempCombined = val['activityCode'][:-3]
                        roundnum = val['activityCode'][-1]
                        doo = True
                        if tempCombined == combinedEvents[0]:
                            tempCombined += '-'+combinedEvents[1]
                        elif tempCombined == combinedEvents[1]:
                            doo = False
                        if doo:
                            schedule.events.append([tempCombined,starttime,endtime])
                            schedule.eventWOTimes.append(tempCombined)
                            already_there.add(val['activityCode'][:-3])
                            schedule.eventTimes[tempCombined] = (starttime,endtime)
                            schedule.entire.append([tempCombined+roundnum,starttime,endtime])

                            if id_room > 0:
                                schedule.sideStageEvents.add(tempCombined)
                    elif val['activityCode'][-1] in ['3','2','4']:
                        tempCombined = val['activityCode'][:-3]
                        roundnum = val['activityCode'][-1]
                        schedule.eventTimes[tempCombined+val['activityCode'][-1]] = (starttime,endtime)
                        schedule.entire.append([tempCombined+roundnum,starttime,endtime])
                else:
                    # if val['activityCode'][:4] == '333f' and val['activityCode'][-1] not in ['3','2','4']:
                    if val['activityCode'][:4] == '333f':
                        pass
                        # tempFm.append([val['activityCode'][:-6]+val['activityCode'][-1],starttime,endtime])
                        # schedule.events.append([val['activityCode'][:-6]+val['activityCode'][-1],starttime,endtime])
                        # schedule.eventWOTimes.append(val['activityCode'][:-6]+val['activityCode'][-1])
                        # schedule.eventTimes[val['activityCode'][:-6]+val['activityCode'][-1]] = (starttime,endtime)
                        # if id_room > 0:
                        # 	schedule.sideStageEvents.add(val['activityCode'][:-6]+val['activityCode'][-1])
                        # # schedule.eventWOTimes.append(val['activityCode'][:-6])
                        # # schedule.eventTimes[val['activityCode'][:-6]] = (starttime,endtime)
                    # elif val['activityCode'][:4] == '333m' and val['activityCode'][-1] not in ['3','2','4']:
                    elif val['activityCode'][:4] == '333m':
                        tempMb.append([val['activityCode'][:-6]+val['activityCode'][-1],starttime,endtime])
                        schedule.mbldCounter += 1
                        if schedule.mbldCounter != int(val['activityCode'][-1]):
                            schedule.mbldCounter -= 1
                        schedule.events.append([val['activityCode'][:-6]+val['activityCode'][-1],starttime,endtime])
                        schedule.eventWOTimes.append(f"333mbf{val['activityCode'][-1]}")
                        schedule.eventTimes[f"333mbf{val['activityCode'][-1]}"] = (starttime,endtime)
                        if id_room > 0:
                            schedule.sideStageEvents.add(val['activityCode'][:-6]+val['activityCode'][-1])
                        # schedule.eventWOTimes.append(f"333mbf")
                        # schedule.eventTimes[f"333mbf"] = (starttime,endtime)
                    schedule.entire.append([val['activityCode'][:-6]+val['activityCode'][-1]+val['activityCode'][-4:-3],starttime,endtime])
            else:
                fs = f"{val['activityCode']}0"
                schedule.entire.append([fs,starttime,endtime])
    # if len(tempMb) <2: # not used for its purpose in the end
    # 	schedule.events += tempMb 
    # else:
    # 	schedule.unpred.add("333mbf")
    # if len(tempFm) <2: # not used for its purpose in the end
    # 	schedule.events += tempFm
    # else:
    # 	schedule.unpred.add("333fm")
    if allCombinedEvents[0]: # That there is actually some user input for combining events
        if allCombinedEvents[0][0] == 'all':
            schedule.allCombinedEvents.append(list(set(schedule.eventWOTimes)))
        else:
            for setOfEvents in allCombinedEvents:
                for event in setOfEvents:
                    if event in set(schedule.eventWOTimes):
                        pass
                    else:
                        raise ValueError('Non-hosted event name entered as a combined event')
                # newSetOfEvent = [event.unescape() for event in setOfEvents]
                schedule.allCombinedEvents.append(setOfEvents)
    schedule.extractSetOfCombinedEvents()
    schedule.order() # Order the events by time in schedule
    schedule.getDaySplit() # See which events are each day
    schedule.organizers = organizers # Storing list of organizers and delegates
    schedule.delegates = delegates
    schedule.timezone = timezone
    schedule.order_entire()
    schedule.identifyOverlap() # See which events overlap. Doesn't account full overlaps, i.e. for events with same start/ending time
    # just1List = ['333fm','444bf','555bf','333mbf']
    just1List = ['333fm','444bf','555bf']
    if schedule.mbldCounter:
        for person in personInfo:
            if '333mbf' in personInfo[person].events:
                personInfo[person].events.remove('333mbf')
                for i in range(1,schedule.mbldCounter+1):
                    personInfo[person].events.add(f"333mbf{i}")
                    personInfo[person].prs[f"333mbf{i}"] = personInfo[person].prs[f"333mbf"]
        for i in range(1,schedule.mbldCounter+1):
            just1List.append(f"333mbf{i}")
    for person in personInfo: # Counting the combined events as one
        already =False
        for event in personInfo[person].events:
            if event in [combinedEvents[0],combinedEvents[1]] and not already:
                schedule.eventCompetitors[combinedEvents[0]+'-'+combinedEvents[1]].append(person)
                already =True
            elif event not in [combinedEvents[0],combinedEvents[1]]: 
                schedule.eventCompetitors[event].append(person)
    schedule.orderCompetitors(personInfo,combinedEvents[0]+'-'+combinedEvents[1]) # Ordering competitors by rank (used in group making and getting scramblers)
    if just1GroupofBigBLD:
        getGroupCount(schedule,fixed,stations,customGroups,just1List) # Getting the amount of groups needed
    else:
        getGroupCount(schedule,fixed,stations,customGroups) # Getting the amount of groups needed
    for event in schedule.groups:
        if len(schedule.groups[event]) > schedule.maxAmountGroups:
            schedule.maxAmountGroups = len(schedule.groups[event])
    schedule.getIndividualGroupTimes() # Seeing the start/end time of each group
    getAvailableDuring(personInfo,schedule,combinedEvents) # Identify during which events people should be present based on their registration

    for event in data['events']:
        schedule.timelimits[event['rounds'][0]['id'].split('-')[0]] = (event['rounds'][0]['timeLimit'],event['rounds'][0]['cutoff'])
        for idx, Round in enumerate(event['rounds']):
            if Round.get('linkedRounds'):
                if set(Round['linkedRounds']) != {f"{event['id']}-r1", f"{event['id']}-r2"}:
                    raise NotImplementedError(f"Only linked first and second rounds are supported: {Round['id']}")
                schedule.dualEvents.add(event['id'])
            if 'participationRuleset' in Round:
                ruleset = Round['participationRuleset']
                if ruleset.get('reservedPlaces') is not None:
                    raise NotImplementedError(f"Reserved places are not supported for {Round['id']}")
                source = ruleset['participationSource']
            elif idx == 0:
                source = {'type':'registrations'}
            else:
                previous = event['rounds'][idx-1]
                advancement = previous['advancementCondition']
                if not advancement:
                    raise ValueError(f"No advancement condition from {previous['id']} to {Round['id']}")
                source = {
                    'type':'round',
                    'roundId':previous['id'],
                    'resultCondition':{'type':advancement['type'],'value':advancement['level']}
                }
            schedule.participationSources[Round['id']] = source
    getSubSeqGroupCount(1,schedule,text_log)
    schedule.getSubSeqGroupTimes()
    if schedule.mbldCounter:
        for i in range(1,schedule.mbldCounter+1):
            schedule.timelimits[f"333mbf{i}"] = schedule.timelimits[event['rounds'][0]['id'].split('-')[0]]

    return schedule